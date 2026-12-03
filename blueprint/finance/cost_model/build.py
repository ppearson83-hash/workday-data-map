#!/usr/bin/env python3
"""FIN-004 running-cost model.

Reads inputs.json (prices with sources, drivers marked measured or assumed), model_calls.json (AI-012: model
calls per process, by tier, with sourced prices) and measured.json (what the traced reference runs used), and writes
cost_model.json (every band's lines and totals, rung unit costs, plan limits) and README.md
(the short page). Run with --check to fail when the committed outputs are stale.
"""
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
INPUTS = HERE / "inputs.json"
MODEL_CALLS = HERE / "model_calls.json"
MEASURED = HERE / "measured.json"
OUT_JSON = HERE / "cost_model.json"
OUT_MD = HERE / "README.md"


def cents(x):
    return round(x + 1e-9, 2)


class Model:
    def __init__(self, inputs, calls=None):
        self.i = inputs
        self.c = calls if calls is not None else json.loads(MODEL_CALLS.read_text())
        self.p = {k: v["value"] for k, v in inputs["prices"].items()}
        self.p.update({k: v["value"] for k, v in self.c["prices"].items()})
        self.d = {k: v["value"] for k, v in inputs["drivers"].items()}

    # ---------- usage per headcount ----------
    def requests(self, h):
        return h * self.d["api_requests_per_employee_month"] + self.d["fixed_requests_per_month"]

    def db_gb(self, h):
        return h * self.d["db_mb_per_employee_year"] * self.d["retention_years"] / 1000

    def documents_gb(self, h):
        months = 12 * self.d["retention_years"]
        return h * self.d["documents_per_employee_month"] * self.d["document_kb"] * months / 1e6

    def backups_gb(self, h):
        return self.db_gb(h) * self.d["backup_compression_ratio"] * self.d["offsite_backup_copies"]

    def r2_gb(self, h):
        return self.documents_gb(h) + self.backups_gb(h)

    def egress_gb(self, h):
        return self.requests(h) * self.d["egress_kb_per_request"] / 1e6

    def queue_ops(self, h):
        return h * self.d["outbox_events_per_employee_month"] * self.d["queue_ops_per_event"]

    def size(self, h):
        for s in self.i["compute_by_band"]["sizes"]:
            if h <= s["up_to_headcount"]:
                return s
        raise ValueError(f"no compute size defined for {h} people")

    # ---------- model calls ----------
    def call_cost(self, model, calls, input=0, output=0, cache_write=0, cache_read=0, batch=False):
        r = self.p[model]
        per_call = (input * r["input"] + cache_write * r["cache_write_5m"]
                    + cache_read * r["cache_read"] + output * r["output"]) / 1e6
        if batch:
            per_call *= self.p["claude_batch_discount"]
        return calls * per_call

    def effective_tier(self, tier, use=None):
        """The tier a call runs at under a model_use setting (as_listed, free or none)."""
        use = use or self.c["model_use"]
        if use not in self.c["model_use_options"]:
            raise ValueError(f"model_use must be one of {', '.join(self.c['model_use_options'])}, not {use!r}")
        if tier not in self.c["tiers"]:
            raise ValueError(f"unknown tier {tier!r}: tiers are {', '.join(self.c['tiers'])}")
        if use == "none" or tier == "none":
            return "none"
        return "free" if use == "free" else tier

    def tier(self, r, use=None):
        """The tier a process runs at under the chosen model_use."""
        return self.effective_tier(r["tier"], use)

    def tier_of_model(self, model):
        """The tier a priced model name (as in inputs.json rungs) belongs to, from the tiers table."""
        for k, t in self.c["tiers"].items():
            if t["price"] == model:
                return k
        raise ValueError(f"model {model!r} is not the price of any tier in model_calls.json")

    def neurons(self, calls, input=0, output=0, cache_write=0, cache_read=0):
        """Workers AI neurons for these calls, at the assumed neurons per million tokens (cache tokens count as input)."""
        k = self.c["workers_ai"]["neurons_per_million_tokens"]["value"]
        return calls * ((input + cache_write + cache_read) * k["input"] + output * k["output"]) / 1e6

    def ai_rows(self, h, module=None, use=None):
        out = []
        for r in self.c["rows"]:
            if module and r["module"] != module:
                continue
            n = r["instances"] * (h if r["per"] == "employee_month" else 1)
            price = self.c["tiers"][self.tier(r, use)]["price"]
            cost = 0.0
            if price:
                cost = self.call_cost(price, n * r["calls_per_instance"], r["input"], r["output"],
                                      r["cache_write"], r["cache_read"], r["batch"] and price.startswith("claude_"))
            out.append((r["process"], cents(cost)))
        return out

    def allowance(self, h, use=None):
        """Workers AI neurons a month from the processes on the free tier, against 30 x the daily free allowance."""
        neurons = 0.0
        for r in self.c["rows"]:
            if self.tier(r, use) != "free":
                continue
            n = r["instances"] * (h if r["per"] == "employee_month" else 1) * r["calls_per_instance"]
            neurons += self.neurons(n, r["input"], r["output"], r["cache_write"], r["cache_read"])
        days = self.c["workers_ai"]["days_per_month"]["value"]
        allowed = self.p["workers_ai_free_neurons_per_day"] * days
        over = max(0.0, neurons - allowed)
        return {"headcount": h, "neurons_per_month": round(neurons), "allowance_per_month": allowed,
                "exceeded": neurons > allowed, "over_by_neurons": round(over),
                "over_allowance_charge": cents(over / 1000 * self.p["workers_ai_neurons_overage"])}

    # ---------- band lines ----------
    def band(self, h):
        p = self.p
        size = self.size(h)
        req = self.requests(h)
        lines = []

        def add(key, label, amount, formula):
            lines.append({"line": key, "label": label, "monthly": cents(amount), "formula": formula})

        add("workers_base", "Cloudflare Workers Paid base", p["cf_workers_paid_base"], "flat")
        add("workers_requests", "Worker requests over the included 10M",
            max(0, req - p["cf_workers_requests_included"]) / 1e6 * p["cf_workers_requests_overage"],
            f"max(0, {req:,.0f} - 10M) / 1M x {p['cf_workers_requests_overage']}")
        cpu = req * self.d["cpu_ms_per_request"]
        add("workers_cpu", "Worker CPU over the included 30M ms",
            max(0, cpu - p["cf_workers_cpu_included"]) / 1e6 * p["cf_workers_cpu_overage"],
            f"max(0, {cpu:,.0f} - 30M) / 1M x {p['cf_workers_cpu_overage']}")
        ops = self.queue_ops(h)
        add("queues", "Queue operations (event outbox) over the included 1M",
            max(0, ops - p["cf_queues_ops_included"]) / 1e6 * p["cf_queues_ops_overage"],
            f"max(0, {ops:,.0f} - 1M) / 1M x {p['cf_queues_ops_overage']}")
        r2 = self.r2_gb(h)
        add("r2_storage", "R2 storage for documents and off-site backups over 10 GB",
            max(0, r2 - p["cf_r2_storage_included"]) * p["cf_r2_storage"],
            f"max(0, {r2:.1f} GB - 10) x {p['cf_r2_storage']}")
        class_a = h * self.d["documents_per_employee_month"] + 31
        add("r2_writes", "R2 writes (Class A) over the included 1M",
            max(0, class_a - p["cf_r2_class_a_included"]) / 1e6 * p["cf_r2_class_a"],
            f"max(0, {class_a:,.0f} - 1M) / 1M x {p['cf_r2_class_a']}")
        add("supabase_base", "Supabase Pro base (includes one Micro)", p["supabase_pro_base"], "flat")
        comp = p[f"supabase_compute_{size['supabase']}"] - p["supabase_compute_credit"]
        add("supabase_compute", "Supabase compute size above Micro (net of credit)", comp,
            f"{p['supabase_compute_' + size['supabase']]} - {p['supabase_compute_credit']} credit")
        db = self.db_gb(h)
        add("supabase_disk", "Database disk over 8 GB",
            max(0, db - p["supabase_disk_included"]) * p["supabase_disk_overage"],
            f"max(0, {db:.1f} GB - 8) x {p['supabase_disk_overage']}")
        eg = self.egress_gb(h)
        add("supabase_egress", "Database egress over 250 GB",
            max(0, eg - p["supabase_egress_included"]) * p["supabase_egress_overage"],
            f"max(0, {eg:.1f} GB - 250) x {p['supabase_egress_overage']}")
        add("supabase_mau", "Sign-ins over 100,000 monthly active users",
            max(0, h - p["supabase_mau_included"]) * p["supabase_mau_overage"],
            f"max(0, {h} - 100,000) x {p['supabase_mau_overage']}")
        mins = self.d["backup_job_minutes_per_day"] * 30
        add("backup_job", "Nightly backup job in GitHub Actions", mins * p["github_actions_linux_minute"],
            f"{mins} min x {p['github_actions_linux_minute']}")
        n, runs, per = (self.d[k] for k in ("integrations", "integration_runs_per_month", "integration_job_minutes_per_run"))
        add("integration_runs", "Generated integration runs in GitHub Actions (INT-020)",
            n * runs * per * p["github_actions_linux_minute"],
            f"{n} integrations x {runs} runs x {per} min x {p['github_actions_linux_minute']}")
        ai = self.ai_rows(h)
        formula = f"sum of the processes in model_calls.json (model_use {self.c['model_use']})"
        if any(self.tier(r) == "free" for r in self.c["rows"]):
            al = self.allowance(h)
            ai.append(("workers_ai_over_allowance", al["over_allowance_charge"]))
            formula += (f" + Workers AI neurons over the free allowance: max(0, {al['neurons_per_month']:,} - "
                        f"{al['allowance_per_month']:,}) / 1,000 x {p['workers_ai_neurons_overage']}")
        add("model_calls", "Model calls", sum(c for _, c in ai), formula)

        infra = cents(sum(l["monthly"] for l in lines if l["line"] != "model_calls"))
        total = cents(sum(l["monthly"] for l in lines))
        neon = cents(size["neon_cu"] * self.d["neon_active_hours_per_month"] * p["neon_launch_cu_hour"]
                     + db * p["neon_launch_storage"])
        supa = cents(sum(l["monthly"] for l in lines if l["line"].startswith("supabase_")))
        return {
            "headcount": h,
            "lines": lines,
            "model_calls_by_process": [{"process": k, "monthly": c} for k, c in ai],
            "monthly_total": total,
            "annual_total": cents(total * 12),
            "monthly_without_models": infra,
            "annual_without_models": cents(infra * 12),
            "per_employee_month": cents(total / h),
            "not_included": {
                "operating_staff": self.i["owner_inputs"]["operating_staff_cost_per_month"],
                "workday_comparison_per_year": None if self.i["owner_inputs"]["workday_subscription_per_employee_year"] is None
                else cents(self.i["owner_inputs"]["workday_subscription_per_employee_year"] * h),
            },
            "alternative_database": {"plan": "Neon Launch", "monthly": neon, "replaces_supabase_lines": supa,
                                     "note": f"{size['neon_cu']} CU x {self.d['neon_active_hours_per_month']} h + storage; no built-in auth or REST API, and 7-day restore window."},
            "usage": {"requests": round(req), "db_gb": round(db, 2), "r2_gb": round(r2, 2),
                      "egress_gb": round(eg, 2), "queue_ops": round(ops), "compute": size["supabase"]},
        }

    # ---------- plan limits ----------
    def limits(self):
        p, d = self.p, self.d
        per_req = d["api_requests_per_employee_month"]
        r2_per_emp = self.r2_gb(1)
        out = [
            ("R2 free storage (10 GB)", p["cf_r2_storage_included"] / r2_per_emp, "overage at 0.015 USD per GB"),
            ("Supabase Micro compute (assumed size)", self.i["compute_by_band"]["sizes"][0]["up_to_headcount"] + 1, "move to Small"),
            ("Supabase Pro disk (8 GB)", p["supabase_disk_included"] / self.db_gb(1), "overage at 0.125 USD per GB"),
            ("Supabase Small compute (assumed size)", self.i["compute_by_band"]["sizes"][1]["up_to_headcount"] + 1, "move to Medium"),
            ("Supabase Medium compute (assumed size)", self.i["compute_by_band"]["sizes"][2]["up_to_headcount"] + 1, "move to Large; not priced here"),
            ("Workers Free 100,000 requests a day (pilot only)", p["cf_workers_free_requests_per_day"] / (per_req / 22), "not used by any band"),
            ("Queues 1M operations", p["cf_queues_ops_included"] / (d["outbox_events_per_employee_month"] * d["queue_ops_per_event"]), "overage at 0.40 USD per million"),
            ("Workers Paid 30M CPU ms", (p["cf_workers_cpu_included"] / d["cpu_ms_per_request"] - d["fixed_requests_per_month"]) / per_req, "overage at 0.02 USD per million ms"),
            ("Workers Paid 10M requests", (p["cf_workers_requests_included"] - d["fixed_requests_per_month"]) / per_req, "overage at 0.30 USD per million"),
            ("Supabase Pro 250 GB egress", p["supabase_egress_included"] * 1e6 / d["egress_kb_per_request"] / per_req, "overage at 0.09 USD per GB"),
            ("Supabase Pro 100,000 MAU", p["supabase_mau_included"], "overage per user"),
        ]
        rows = sorted(({"limit": n, "headcount": int(math.ceil(hc)), "then": t} for n, hc, t in out),
                      key=lambda r: r["headcount"])
        return rows

    # ---------- rungs ----------
    def rungs(self, bands):
        r = self.i["rungs"]
        rate = self.i["owner_inputs"]["reviewer_hourly_rate"]

        def call(spec, runs=1):
            """A rung's model calls, at the tier of its model under model_use (free: Workers AI price, none: 0)."""
            v = spec["value"]
            price = self.c["tiers"][self.effective_tier(self.tier_of_model(v["model"]))]["price"]
            if not price:
                return 0.0
            return self.call_cost(price, v["calls"] * runs, v.get("input", 0), v.get("output", 0),
                                  0, v.get("cache_read", 0))

        def reviewer(hours):
            return {"hours": hours, "cost": None if rate is None else cents(hours * rate)}

        out = {}
        a = r["assessment_run"]["drivers"]
        calls = a["checks"]["value"] * a["workday_calls_per_check"]["value"]
        reqs = math.ceil(calls / a["workday_calls_per_request"]["value"])
        model = cents(call(a["finding_call"]) + call(a["synthesis_call"]))
        out["assessment_run"] = {"label": r["assessment_run"]["label"],
                                 "formula": "checks x calls per check / 45 Worker requests (free plan) + finding calls + synthesis call + reviewer hours x rate",
                                 "workday_calls": calls, "worker_requests": reqs,
                                 "model_calls": model, "infrastructure": 0.0, "unit_cost_excl_reviewer": model,
                                 "reviewer": reviewer(a["reviewer_hours"]["value"]), "note": r["assessment_run"]["note"]}
        b = r["integration_build"]["drivers"]
        model = cents(call(b["build_calls"]))
        ci = cents(b["ci_minutes"]["value"] * self.p["github_actions_linux_minute"])
        out["integration_build"] = {"label": r["integration_build"]["label"],
                                    "formula": "build calls + CI minutes x 0.006 + reviewer hours x rate",
                                    "model_calls": model, "infrastructure": ci, "unit_cost_excl_reviewer": cents(model + ci),
                                    "reviewer": reviewer(b["reviewer_hours"]["value"])}
        c = r["integration_run_month"]["drivers"]
        runs = c["runs_per_month"]["value"]
        infra = cents(runs * c["job_minutes_per_run"]["value"] * self.p["github_actions_linux_minute"])
        model = cents(call(c["triage_call"], runs))
        out["integration_run_month"] = {"label": r["integration_run_month"]["label"],
                                        "formula": "runs x job minutes x 0.006 (GitHub Actions) + one triage call per run",
                                        "model_calls": model, "infrastructure": infra,
                                        "unit_cost_excl_reviewer": cents(model + infra), "reviewer": reviewer(0),
                                        "note": r["integration_run_month"]["note"]}
        per_band = []
        for bd in bands:
            floor = cents(sum(l["monthly"] for l in bd["lines"] if l["line"] in ("workers_base", "supabase_base", "supabase_compute")))
            fin = cents(sum(c for _, c in self.ai_rows(bd["headcount"], module="finance")))
            per_band.append({"headcount": bd["headcount"], "platform_floor": floor, "finance_model_calls": fin,
                             "monthly": cents(floor + fin)})
        out["module_alongside"] = {"label": r["module_alongside"]["label"],
                                   "formula": "Workers base + Supabase base + compute upgrade + Finance model calls",
                                   "by_band": per_band, "note": r["module_alongside"]["note"]}
        m = r["migration"]["drivers"]
        model = cents(call(m["mapping_calls"]))
        ci = cents(m["ci_minutes"]["value"] * self.p["github_actions_linux_minute"])
        out["migration"] = {"label": r["migration"]["label"],
                            "formula": "mapping calls + CI minutes x 0.006 + reviewer hours x rate, then the band total each month",
                            "model_calls": model, "infrastructure": ci, "unit_cost_excl_reviewer": cents(model + ci),
                            "reviewer": reviewer(m["reviewer_hours"]["value"]), "note": r["migration"]["note"]}
        return out

    def build(self):
        bands = [self.band(h) for h in self.i["bands"]]
        limits = self.limits()
        for bd in bands:
            h = bd["headcount"]
            bd["limits_already_passed"] = [l["limit"] for l in limits if l["headcount"] <= h and "pilot" not in l["limit"]]
            nxt = next(l for l in limits if l["headcount"] > h and "pilot" not in l["limit"])
            bd["next_limit"] = nxt
        free = {"note": "Every process on the free Workers AI tier (model_use free), whatever model_use is set: neurons a month "
                        "against 30 x the daily free allowance. Under model_use free the excess is charged in the model-call line.",
                "by_band": [self.allowance(bd["headcount"], use="free") for bd in bands]}
        return {"meta": self.i["meta"], "stack": self.i["stack"], "bands": bands, "plan_limits": limits,
                "rungs": self.rungs(bands), "model_calls": self.model_calls(), "workers_ai_free_allowance": free,
                "owner_inputs": self.i["owner_inputs"]}

    # ---------- AI-012: model calls per process, assumed against measured ----------
    def model_calls(self, measured=None):
        if measured is None:
            measured = json.loads(MEASURED.read_text()) if MEASURED.exists() else {"processes": {}}
        stand_in = measured.get("meta", {}).get("stand_in") is True
        tol = self.c["tolerance"]
        rows = []
        for r in self.c["rows"]:
            tier = self.tier(r)
            price = self.c["tiers"][tier]["price"]
            src = self.c["prices"].get(price) if price else None
            per = r["calls_per_instance"]
            assumed = None if tier == "none" else {"input_tokens": per * (r["input"] + r["cache_write"] + r["cache_read"]),
                                                   "output_tokens": per * r["output"]}
            m = measured["processes"].get(r["trace_process"]) if r["trace_process"] else None
            row = {"process": r["process"], "module": r["module"], "listed_tier": r["tier"], "tier": tier,
                   "price": price, "price_source": src["source"] if src else None, "price_read_on": src["read_on"] if src else None,
                   "status": r["status"], "assumed_per_instance": assumed,
                   "cost_per_instance": round(self.call_cost(price, per, r["input"], r["output"], r["cache_write"],
                                                             r["cache_read"], r["batch"] and price.startswith("claude_")) if price else 0, 4),
                   "trace_process": r["trace_process"], "measured_per_instance": None, "comparison": None,
                   "difference": None, "outside_tolerance": None}
            if tier == "free":
                row["neurons_per_instance"] = round(self.neurons(per, r["input"], r["output"], r["cache_write"], r["cache_read"]))
            if m:
                got = {"input_tokens": m["input_tokens_per_run"], "output_tokens": m["output_tokens_per_run"]}
                row.update(measured_per_instance=got, measured_runs=m["runs"])
                if stand_in:
                    row["comparison"] = "stand-in, not compared"
                elif tier == "free":
                    d = {k: round((got[k] - assumed[k]) / assumed[k], 4) if assumed[k] else None for k in assumed}
                    known = [v for v in d.values() if v is not None]
                    row.update(comparison="input and output separately", difference_by=d,
                               difference=max(known, key=abs) if known else None,
                               outside_tolerance=any(abs(v) > tol for v in known))
                elif tier != "none":
                    rate = self.p[price]
                    a = assumed["input_tokens"] * rate["input"] + assumed["output_tokens"] * rate["output"]
                    g = got["input_tokens"] * rate["input"] + got["output_tokens"] * rate["output"]
                    diff = round((g - a) / a, 4) if a else None
                    row.update(comparison="cost-weighted at the tier's input and output price", difference=diff,
                               outside_tolerance=diff is not None and abs(diff) > tol)
            rows.append(row)
        return {"model_use": self.c["model_use"], "tolerance": tol, "measured_source": measured.get("meta", {}).get("measured_from"),
                "measured_stand_in": stand_in, "processes": rows}


def usd(x):
    return "empty" if x is None else f"${x:,.2f}"


def render_md(m, inputs, calls):
    b = m["bands"]
    hs = [x["headcount"] for x in b]
    L = []
    w = L.append
    w("# Finance: running cost by headcount band (FIN-004)")
    w("")
    w("Generated by `build.py` from `inputs.json`, `model_calls.json` and `measured.json`. Do not edit by hand. Prices read on "
      f"{m['meta']['prices_read_on']}, in USD. {m['meta']['steady_state']}")
    w("")
    w("## Totals")
    w("")
    w("| | " + " | ".join(f"{h:,} people" for h in hs) + " |")
    w("|---|" + "---:|" * len(hs))
    w("| Monthly, all lines | " + " | ".join(usd(x["monthly_total"]) for x in b) + " |")
    w("| Annual, all lines | " + " | ".join(usd(x["annual_total"]) for x in b) + " |")
    w("| Monthly without model calls | " + " | ".join(usd(x["monthly_without_models"]) for x in b) + " |")
    w("| Annual without model calls | " + " | ".join(usd(x["annual_without_models"]) for x in b) + " |")
    w("| Per employee per month | " + " | ".join(usd(x["per_employee_month"]) for x in b) + " |")
    w("| Operating staff | " + " | ".join(usd(x["not_included"]["operating_staff"]) for x in b) + " |")
    w("| Workday, for comparison (per year) | " + " | ".join(usd(x["not_included"]["workday_comparison_per_year"]) for x in b) + " |")
    w("")
    w("Operating staff stays empty until the owner supplies a figure (open question on FIN-004). The Workday comparison "
      "stays empty: the model never carries a Workday price. Neither is in the totals.")
    w("")
    w("## Lines (monthly)")
    w("")
    w("| Line | " + " | ".join(f"{h:,}" for h in hs) + " |")
    w("|---|" + "---:|" * len(hs))
    for idx, line in enumerate(b[0]["lines"]):
        w(f"| {line['label']} | " + " | ".join(usd(x['lines'][idx]['monthly']) for x in b) + " |")
    w("| **Total** | " + " | ".join(f"**{usd(x['monthly_total'])}**" for x in b) + " |")
    w("")
    w("Model calls by process:")
    w("")
    w("| Process | " + " | ".join(f"{h:,}" for h in hs) + " |")
    w("|---|" + "---:|" * len(hs))
    for idx, row in enumerate(b[0]["model_calls_by_process"]):
        w(f"| {row['process']} | " + " | ".join(usd(x['model_calls_by_process'][idx]['monthly']) for x in b) + " |")
    w("")
    w("## Stack")
    w("")
    for k, v in m["stack"].items():
        w(f"- {k.replace('_', ' ').capitalize()}: {v}")
    w("")
    w("Not used by any band, because the design notes rule them out for production:")
    w("")
    for k, v in inputs["unsuitable_for_production"].items():
        w(f"- {k}: {v}")
    w("")
    w(inputs["pilot_stack"]["note"])
    w("")
    w("Alternative database, Neon Launch, per month: " + ", ".join(
        f"{x['headcount']:,} people {usd(x['alternative_database']['monthly'])} (vs {usd(x['alternative_database']['replaces_supabase_lines'])} Supabase)"
        for x in b) + ". Neon is cheaper at these sizes but has no built-in sign-in or REST API, which the blueprint uses from Supabase.")
    w("")
    w("## Plan limits")
    w("")
    w("| Band | Limits already passed (paying overage or a bigger size) | Next limit | Hit at |")
    w("|---|---|---|---:|")
    for x in b:
        w(f"| {x['headcount']:,} | {', '.join(x['limits_already_passed']) or 'none'} | {x['next_limit']['limit']} | {x['next_limit']['headcount']:,} people |")
    w("")
    w("All limits in headcount order:")
    w("")
    w("| Limit | Hit at | Then |")
    w("|---|---:|---|")
    for l in m["plan_limits"]:
        w(f"| {l['limit']} | {l['headcount']:,} people | {l['then']} |")
    w("")
    w("## Cost per rung of the adoption ladder")
    w("")
    w("Reviewer hours are shown; their cost stays empty until the owner gives a rate.")
    w("")
    w("| Rung | Formula | Model calls | Infrastructure | Unit cost (excl. reviewer) | Reviewer hours |")
    w("|---|---|---:|---:|---:|---:|")
    r = m["rungs"]
    for k in ("assessment_run", "integration_build", "integration_run_month", "migration"):
        x = r[k]
        w(f"| {x['label']} | {x['formula']} | {usd(x['model_calls'])} | {usd(x['infrastructure'])} | {usd(x['unit_cost_excl_reviewer'])} | {x['reviewer']['hours']} |")
    ma = r["module_alongside"]
    w(f"| {ma['label']} | {ma['formula']} | see below | see below | " + ", ".join(
        f"{y['headcount']:,}: {usd(y['monthly'])}" for y in ma["by_band"]) + " | 0 |")
    w("")
    for k in ("assessment_run", "integration_run_month", "module_alongside", "migration"):
        if r[k].get("note"):
            w(f"- {r[k]['label']}: {r[k]['note']}")
    w("")
    w("## Drivers")
    w("")
    w("| Driver | Value | Status | Note |")
    w("|---|---:|---|---|")
    for k, v in inputs["drivers"].items():
        w(f"| {k} | {v['value']} | {v['status']} | {v['note']} |")
    cb = inputs["compute_by_band"]
    w(f"| compute size by band | " + ", ".join(f"up to {s['up_to_headcount']:,}: {s['supabase']}" for s in cb["sizes"]) + f" | {cb['status']} | {cb['note']} |")
    w("")
    mc = m["model_calls"]
    w("## Model calls per process (AI-012)")
    w("")
    w(f"From model_calls.json. {calls['meta']['note']} Model use: **{mc['model_use']}** "
      f"({calls['model_use_options'][mc['model_use']]}). Tiers:")
    w("")
    for k, v in calls["tiers"].items():
        w(f"- {k}: {v['note']}")
    w("")
    eff = {x["process"]: x["tier"] for x in mc["processes"]}
    w("| Process | Per | Instances | Calls each | Listed tier | Effective tier | Input | Cache write | Cache read | Output | Batch | Status |")
    w("|---|---|---:|---:|---|---|---:|---:|---:|---:|---|---|")
    for x in calls["rows"]:
        w(f"| {x['process']} | {x['per'].replace('_', ' ')} | {x['instances']} | {x['calls_per_instance']} | {x['tier']} | {eff[x['process']]} | {x['input']:,} | {x['cache_write']:,} | {x['cache_read']:,} | {x['output']:,} | {'yes' if x['batch'] else 'no'} | {x['status']} |")
    w("")
    w(f"Assumed against measured, tokens per instance (input including cache, then output). On a priced tier the "
      f"difference is cost-weighted at the tier's input and output price; on the free tier input and output are compared "
      f"separately. A difference over {mc['tolerance']:.0%} is flagged. Measured: {mc['measured_source'] or 'nothing measured yet'}."
      + (" These are stand-in figures, so they are shown but not compared." if mc["measured_stand_in"] else ""))
    w("")
    w("| Process | Tier | Price | Price source | Read on | Cost per instance | Assumed | Measured | Difference |")
    w("|---|---|---|---|---|---:|---|---|---|")
    for x in mc["processes"]:
        a = x["assumed_per_instance"]
        g = x["measured_per_instance"]
        meas = f"{g['input_tokens']:,} in, {g['output_tokens']:,} out ({x['measured_runs']} run{'s' if x['measured_runs'] != 1 else ''})" if g else "not traced yet"
        if x["comparison"] == "stand-in, not compared":
            diff = "stand-in, not compared"
        elif x["difference"] is None:
            diff = ""
        elif x.get("difference_by"):
            diff = ", ".join(f"{k.split('_')[0]} {v:+.0%}" for k, v in x["difference_by"].items() if v is not None)
        else:
            diff = f"{x['difference']:+.0%}"
        if x["outside_tolerance"]:
            diff += " **outside tolerance**"
        assumed = "" if a is None else f"{a['input_tokens']:,} in, {a['output_tokens']:,} out"
        w(f"| {x['process']} | {x['tier']} | {x['price'] or 'none'} | {x['price_source'] or ''} | {x['price_read_on'] or ''} | "
          f"${x['cost_per_instance']:,.4f} | {assumed} | {meas} | {diff} |")
    w("")
    fa = m["workers_ai_free_allowance"]
    wa = calls["workers_ai"]
    k = wa["neurons_per_million_tokens"]
    w("### Free Workers AI allowance")
    w("")
    w(f"{fa['note']} Neurons per million tokens: {k['value']['input']:,} input, {k['value']['output']:,} output "
      f"({k['status']}). {k['note']} Days a month: {wa['days_per_month']['value']} ({wa['days_per_month']['status']}). "
      f"{wa['days_per_month']['note']}")
    w("")
    w("| Band | Neurons a month | Free allowance a month | Exceeded | Over by (neurons) | Charge for the excess |")
    w("|---:|---:|---:|---|---:|---:|")
    for x in fa["by_band"]:
        w(f"| {x['headcount']:,} | {x['neurons_per_month']:,} | {x['allowance_per_month']:,} | {'yes' if x['exceeded'] else 'no'} | "
          f"{x['over_by_neurons']:,} | {usd(x['over_allowance_charge'])} |")
    w("")
    w("## Prices")
    w("")
    w("| Price | Value | Unit | Plan | Source | Read on |")
    w("|---|---|---|---|---|---|")
    for k, v in {**inputs["prices"], **calls["prices"]}.items():
        val = v["value"] if not isinstance(v["value"], dict) else ", ".join(f"{a} {b}" for a, b in v["value"].items())
        w(f"| {k} | {val} | {v['unit']} | {v['plan']} | {v['source']} | {v['read_on']} |")
    w("")
    w("Token counts assume the tokenizer of Claude 4.7 and later models. Cache writes use the 5-minute price.")
    w("")
    return "\n".join(L)


def main(argv):
    inputs = json.loads(INPUTS.read_text())
    calls = json.loads(MODEL_CALLS.read_text())
    model = Model(inputs, calls).build()
    js = json.dumps(model, indent=1) + "\n"
    md = render_md(model, inputs, calls)
    if "--check" in argv:
        stale = [p.name for p, t in ((OUT_JSON, js), (OUT_MD, md)) if not p.exists() or p.read_text() != t]
        if stale:
            print("Stale: " + ", ".join(stale) + ". Run python3 blueprint/finance/cost_model/build.py", file=sys.stderr)
            return 1
        print("cost model up to date")
        return 0
    OUT_JSON.write_text(js)
    OUT_MD.write_text(md)
    for b in model["bands"]:
        print(f"{b['headcount']:>5}: {b['monthly_total']:>10,.2f}/month  {b['annual_total']:>11,.2f}/year  (no models {b['monthly_without_models']:,.2f})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
