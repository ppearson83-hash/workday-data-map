#!/usr/bin/env python3
"""Import a customer's market pay survey and compare pay ranges to it (ASM-013).

usage: market.py survey.csv profiles.csv ranges.csv OUT_DIR [--mapping mapping.csv]

survey.csv    survey_job_code, survey_job_title, p25, p50, p75, currency[, location, effective_date]
profiles.csv  job_profile, grade[, job_family]
ranges.csv    grade, range_min, range_mid, range_max, currency
mapping.csv   job_profile, survey_job_code (optional; without it, profiles match survey titles by normalised name)

Writes OUT_DIR/market.json and market.md: every survey row matched to job profiles, the unmatched survey rows and
unmatched profiles listed, and each matched profile's range midpoint against the survey median (P50). The tolerance
comes from benchmark library entry BM-MKT-01. Survey data is licensed to the customer: keep it and the outputs out of
the repository and the public site (use the private snapshot store).
"""
import argparse, csv, json, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "benchmarks"))
import library  # noqa: E402

ENTRY = "BM-RW-06"


def read(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{k.strip().lower().replace(" ", "_"): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def norm(t):
    t = re.sub(r"[^a-z0-9]+", " ", t.lower())
    t = re.sub(r"\b(sr|snr)\b", "senior", t)
    t = re.sub(r"\b(jr|jnr)\b", "junior", t)
    return " ".join(t.split())


def num(v):
    """60000, "60,000", "€60 000", "$1,000.50" -> float; blank or unparseable -> None."""
    t = re.sub(r"[\s,\u00a0\u202f]|[^\d.\-]", "", str(v or ""))
    try:
        return float(t) if t else None
    except ValueError:
        return None


def match(survey, profiles, mapping=None):
    """Return (matched, unmatched_survey, unmatched_profiles). A profile maps to one survey job; a survey job may
    serve several profiles."""
    by_code, by_title, dupes = {}, {}, []
    for i, s in enumerate(survey):
        s["_row"] = i + 2  # line in the file, header is line 1
        code, title = s.get("survey_job_code", ""), norm(s.get("survey_job_title", ""))
        if code and code in by_code:
            dupes.append(dict(s, reason=f"duplicate survey code {code} (first on line {by_code[code]['_row']}); ignored"))
            continue
        if title and title in by_title:
            dupes.append(dict(s, reason=f"duplicate survey title (first on line {by_title[title]['_row']}); ignored"))
            continue
        if code:
            by_code[code] = s
        if title:
            by_title[title] = s
    explicit = {m["job_profile"]: m["survey_job_code"] for m in (mapping or []) if m.get("survey_job_code")}
    matched, bad_codes = [], []
    for p in profiles:
        code = explicit.get(p["job_profile"])
        if code is not None:
            s = by_code.get(code)
            if not s:
                bad_codes.append({"job_profile": p["job_profile"], "survey_job_code": code})
                continue
            how = "mapping file"
        else:
            s = by_title.get(norm(p["job_profile"]))
            how = "title"
        if s:
            matched.append({"job_profile": p["job_profile"], "grade": p.get("grade", ""), "_row": s["_row"],
                            "survey_job_code": s["survey_job_code"],
                            "survey_job_title": s.get("survey_job_title", ""), "matched_by": how,
                            "p25": num(s.get("p25")), "p50": num(s.get("p50")), "p75": num(s.get("p75")),
                            "currency": s.get("currency", "")})
    used = {m.pop("_row") for m in matched}
    done = {m["job_profile"] for m in matched}
    skipped = {d["_row"] for d in dupes}
    return (matched, [dict(s, reason="no job profile maps to it") for s in survey
                      if s["_row"] not in used and s["_row"] not in skipped] + dupes,
            [{"job_profile": p["job_profile"], "reason": next((f"mapped to unknown survey code {b['survey_job_code']}"
                                                              for b in bad_codes if b["job_profile"] == p["job_profile"]),
                                                             "no survey job with this title and no mapping")}
             for p in profiles if p["job_profile"] not in done])


def compare(matched, ranges, tolerance):
    by_grade = {r["grade"]: r for r in ranges}
    out = []
    for m in matched:
        r = by_grade.get(m["grade"])
        row = {"job_profile": m["job_profile"], "grade": m["grade"], "survey_job_code": m["survey_job_code"]}
        if not r:
            out.append(dict(row, status="no_range", note="no pay range for this grade"))
            continue
        lo, hi, mid = num(r.get("range_min")), num(r.get("range_max")), num(r.get("range_mid"))
        if not mid and lo and hi:
            mid = (lo + hi) / 2
        if not r.get("currency") or not m["currency"]:
            out.append(dict(row, status="not_compared", note="currency missing on the range or the survey row"))
            continue
        if r["currency"] != m["currency"]:
            out.append(dict(row, status="not_compared", note=f"range in {r['currency']}, survey in {m['currency']}"))
            continue
        if not mid or not m["p50"]:
            out.append(dict(row, status="not_compared", note="missing midpoint or survey median"))
            continue
        ratio = mid / m["p50"]
        status = "below_market" if ratio < 1 - tolerance else "above_market" if ratio > 1 + tolerance else "competitive"
        out.append(dict(row, status=status, midpoint_to_p50=round(ratio, 3),
                        range_min_at_or_below_p25=(lo <= m["p25"]) if lo and m["p25"] else None))
    return out


def run(survey_path, profiles_path, ranges_path, out_dir, mapping_path=None):
    lib = library.load()
    e = lib["by_id"][ENTRY]
    tol = e["thresholds"]["tolerance"]
    matched, un_s, un_p = match(read(survey_path), read(profiles_path), read(mapping_path) if mapping_path else None)
    comp = compare(matched, read(ranges_path), tol)
    counts = {s: sum(c["status"] == s for c in comp) for s in ("competitive", "below_market", "above_market", "no_range", "not_compared")}
    res = {"library_version": lib["version"], "basis": {"id": ENTRY, "type": e["type"], "citation": e["citation"], "tolerance": tol},
           "matched": matched, "unmatched_survey_rows": un_s, "unmatched_profiles": un_p, "comparison": comp, "counts": counts}
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "market.json").write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    (out / "market.md").write_text(render_md(res), encoding="utf-8")
    return res


def pl(n):
    return f"{n} job profile{'s have a range midpoint' if n != 1 else ' has a range midpoint'}"


def render_md(res):
    c, tol = res["counts"], res["basis"]["tolerance"]
    # counts are per job profile: several profiles can share one grade's range
    o = ["# Pay ranges against market", "",
         f"{len(res['matched'])} job profiles matched to the survey. Unmatched: {len(res['unmatched_profiles'])} "
         f"profile(s) and {len(res['unmatched_survey_rows'])} survey row(s), listed at the end.", "", "## Key insights", ""]
    ins = [
         f"- **{pl(c['below_market'])} more than {tol:.0%} below the market median.** People in these jobs are "
         "paid within a range the market does not offer; expect hiring and retention to suffer first here. Move the midpoint "
         "or confirm the job match.",
         f"- **{pl(c['above_market'])} more than {tol:.0%} above it.** You are paying a premium; make sure it buys "
         "something (scarce skills, location) or plan to narrow it at the next review.",
         f"- **{c['competitive']} job profile{'s are' if c['competitive'] != 1 else ' is'} competitive**, with a range midpoint within {tol:.0%} of the median."]
    o += [x for x, n in zip(ins, (c["below_market"], c["above_market"], c["competitive"])) if n] or ["- No profile could be compared."]
    if c["no_range"] or c["not_compared"]:
        o.append(f"- **{c['no_range'] + c['not_compared']} matched profiles could not be compared** (no range for the "
                 "grade, a currency mismatch or a missing median). Fix these before relying on the picture above.")
    o += ["", "## Comparison", "", "| Job profile | Grade | Survey job | Midpoint / P50 | Status |", "|---|---|---|---|---|"]
    o += [f"| {r['job_profile']} | {r['grade']} | {r['survey_job_code']} | {r.get('midpoint_to_p50', '')} | "
          f"{r['status'].replace('_', ' ')}{(': ' + r['note']) if r.get('note') else ''} |" for r in res["comparison"]]
    o += ["", "## Unmatched", "", "Profiles:"] + [f"- {p['job_profile']}: {p['reason']}" for p in res["unmatched_profiles"]]
    o += ["", "Survey rows:"] + [f"- line {s['_row']}: {s['survey_job_code']} {s.get('survey_job_title', '')}: {s['reason']}"
                                 for s in res["unmatched_survey_rows"]]
    o += ["", f"*Basis ({res['basis']['type']}, library {res['library_version']} entry {res['basis']['id']}):* {res['basis']['citation']}"]
    return "\n".join(o) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for a in ("survey", "profiles", "ranges", "out_dir"):
        ap.add_argument(a)
    ap.add_argument("--mapping")
    a = ap.parse_args()
    r = run(a.survey, a.profiles, a.ranges, a.out_dir, a.mapping)
    print(json.dumps(r["counts"]))
