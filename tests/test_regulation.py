"""ASM-009: regulation packs with effective dates (EU 2023/970 by country, UK gender pay gap)."""
import csv, json, logging, pathlib, re, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assessment" / "regulation"))
import regpack  # noqa: E402
import reg_report as regreport  # noqa: E402

AS_OF = "2027-03-01"


def worker(i, gender, grade, family, base, bonus=0, allowances=0, bik=0, fte=1, country=None, profile=None):
    r = {"id": f"W{i:04}", "gender": gender, "job_profile": profile or f"{family} {grade}", "job_family": family,
         "grade": grade, "mlevel": "Individual", "location": "Site", "fte": str(fte), "hire_date": "2022-01-01",
         "base_pay": str(base), "bonus": str(bonus), "allowances": str(allowances), "benefits_in_kind": str(bik)}
    if country:
        r["country"] = country
    return r


def dataset(tmp, rows, name="frozen_workers.csv"):
    p = tmp / name
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return p


def org(n_per_cat=10, gap=0.1, start=0, country=None, cats=(("G3", "Finance"), ("G4", "Engineering"))):
    """Each category holds n_per_cat women and n_per_cat men; women's base is `gap` below men's; men get the bonus."""
    rows, i = [], start
    for grade, fam in cats:
        for j in range(n_per_cat):
            base = 50000 + 1000 * j
            rows.append(worker(i, "F", grade, fam, round(base * (1 - gap)), bonus=1000 if j < 5 else 0, country=country))
            rows.append(worker(i + 1, "M", grade, fam, base, bonus=2000 if j < 8 else 0, country=country))
            i += 2
    return rows


def rules(rep, reg="EU-2023-970"):
    return {r["id"]: r for r in next(x for x in rep["regulations"] if x["regulation"] == reg)["rules"]}


# ---------- the packs themselves ----------

def test_every_rule_cites_an_article_and_an_effective_date():
    for reg in regpack.PACKS["regulations"]:
        assert reg["instrument"] and reg["in_force_from"] and reg["in_force_basis"] and reg["countries"]
        for r in reg["rules"]:
            assert re.match(r"^(Art|Reg)\. \d+", r["article"]), r
            assert re.match(r"^\d{4}-\d{2}-\d{2}$", r["effective_from"]) and r["effective_from"] >= reg["in_force_from"]
            assert len(r["why"]) > 40 and r["measure"]
        for b in reg["reporting_bands"]:
            assert b["article"] and b["first_due"] > f"{b['first_reporting_year']}"


def test_the_eu_pack_asks_for_every_article_9_measure_and_variable_pay():
    eu = next(r for r in regpack.PACKS["regulations"] if r["id"] == "EU-2023-970")
    arts = {r["article"] for r in eu["rules"]}
    assert {f"Art. 9(1)({x})" for x in "abcdefg"} <= arts and "Art. 7(1)" in arts and "Art. 10(1)" in arts
    assert {r["pay"] for r in eu["rules"] if r["article"] in ("Art. 9(1)(b)", "Art. 9(1)(d)", "Art. 9(1)(e)")} == {"variable"}
    assert set(eu["variable_components"]) == {"bonus", "allowances", "benefits_in_kind"}
    assert len(eu["countries"]) == 27 and "GB" not in eu["countries"]


# ---------- country, size and date pick the rules ----------

def test_selecting_a_country_changes_which_rules_apply(tmp_path):
    p = dataset(tmp_path, org())
    de = regpack.run(p, tmp_path / "de", "DE", 2026, n_workers=300, as_of=AS_OF)
    gb = regpack.run(p, tmp_path / "gb", "GB", 2026, n_workers=300, as_of=AS_OF)
    us = regpack.run(p, tmp_path / "us", "US", 2026, n_workers=300, as_of=AS_OF)
    assert [r["regulation"] for r in de["regulations"]] == ["EU-2023-970"]
    assert [r["regulation"] for r in gb["regulations"]] == ["UK-GPG"]
    assert us["regulations"] == [] and "No regulation pack" in us["note"]
    assert set(rules(gb, "UK-GPG")) == {"UK-8", "UK-9", "UK-10", "UK-11", "UK-12", "UK-13"}
    assert (tmp_path / "de" / "art7_category_averages.csv").exists() and not (tmp_path / "gb" / "art7_category_averages.csv").exists()


def test_a_country_column_limits_the_dataset_to_that_country(tmp_path):
    rows = org(country="DE") + org(start=1000, country="FR", gap=0.3)
    rep = regpack.run(dataset(tmp_path, rows), tmp_path / "o", "DE", 2026, n_workers=300, as_of=AS_OF)
    assert rep["dataset_scope"] == "rows with country DE" and rep["regulations"][0]["workers_compared"] == 40


def test_effective_dates_and_size_bands():
    eu = next(r for r in regpack.PACKS["regulations"] if r["id"] == "EU-2023-970")
    before = {r["id"]: r for r in regpack.applicable(eu, 2026, 300, "2026-06-06")}
    assert not before["EU-9-1-a"]["applies"] and "2026-06-07" in before["EU-9-1-a"]["reason"]
    big = {r["id"]: r for r in regpack.applicable(eu, 2026, 300, AS_OF)}
    assert big["EU-9-1-a"]["applies"] and "2027-06-07" in big["EU-9-1-a"]["reason"]
    mid = {r["id"]: r for r in regpack.applicable(eu, 2027, 200, AS_OF)}
    assert not mid["EU-9-1-a"]["applies"] and "every 3 years" in mid["EU-9-1-a"]["reason"]
    assert {r["id"]: r for r in regpack.applicable(eu, 2029, 200, AS_OF)}["EU-9-1-a"]["applies"]
    small = {r["id"]: r for r in regpack.applicable(eu, 2026, 120, AS_OF)}
    assert not small["EU-9-1-a"]["applies"] and "first report on 2030" in small["EU-9-1-a"]["reason"]
    tiny = {r["id"]: r for r in regpack.applicable(eu, 2026, 40, AS_OF)}
    assert not tiny["EU-9-1-a"]["applies"] and tiny["EU-7"]["applies"]  # the right to information has no size floor
    uk = next(r for r in regpack.PACKS["regulations"] if r["id"] == "UK-GPG")
    assert not {r["id"]: r for r in regpack.applicable(uk, 2026, 249, AS_OF)}["UK-8"]["applies"]
    assert regpack.due(uk["reporting_bands"][0], 2026) == "2027-04-04"


# ---------- the measures ----------

def test_eu_measures_include_variable_pay_not_only_base(tmp_path):
    rep = regpack.run(dataset(tmp_path, org()), tmp_path / "o", "DE", 2026, n_workers=300, as_of=AS_OF)
    r = rules(rep)
    assert rep["gate"]["ok"]
    assert 0.09 < r["EU-9-1-a"]["value"] < 0.2  # total pay, bonus included
    assert r["EU-9-1-b"]["value"] > 0.3 and r["EU-9-1-b"]["basis"] == "workers who received it"
    assert r["EU-9-1-e"] == dict(r["EU-9-1-e"], women=0.5, men=0.8)
    assert [b["band"] for b in r["EU-9-1-f"]["bands"]] == ["lower", "lower middle", "upper middle", "upper"]
    cats = r["EU-9-1-g"]["categories"]
    assert len(cats) == 2 and all(abs(c["base_gap"] - 0.1) < 0.01 and c["variable_gap"] is not None for c in cats)
    assert r["EU-10"]["categories_at_or_over"] == 2 and r["EU-10"]["threshold"] == 0.05
    base_only = regpack.run(dataset(tmp_path, [dict(w, bonus="0") for w in org()], "b.csv"), tmp_path / "b", "DE", 2026,
                            n_workers=300, as_of=AS_OF)
    assert rules(base_only)["EU-9-1-a"]["value"] < r["EU-9-1-a"]["value"]  # the bonus gap reaches the headline


def test_uk_bonus_gap_uses_the_bonus_paid(tmp_path):
    rows = org()
    for w in rows:  # women work half time: their base pay is half, their pay per FTE is unchanged
        if w["gender"] == "F":
            w["fte"], w["base_pay"] = "0.5", str(int(w["base_pay"]) / 2)
    gb = rules(regpack.run(dataset(tmp_path, rows), tmp_path / "o", "GB", 2026, n_workers=300, as_of=AS_OF), "UK-GPG")
    assert gb["UK-10"]["value"] == pytest.approx(0.5, abs=0.01)  # 1000 against 2000, not doubled for part time
    assert gb["UK-8"]["value"] == pytest.approx(0.1, abs=0.02)


# ---------- gates ----------

def test_no_gap_figures_until_categories_and_job_profiles_pass(tmp_path):
    rows = org()
    for w in rows[:4]:
        w["job_family"] = ""  # a profile without a family: PE-03 and JA-01 fail
    rep = regpack.run(dataset(tmp_path, rows), tmp_path / "o", "DE", 2026, n_workers=300, as_of=AS_OF)
    assert not rep["gate"]["ok"] and set(rep["gate"]["failed"]) == {"PE-03", "JA-01"}
    for r in rules(rep).values():
        assert r.get("withheld") and "PE-03" in r["note"] and "value" not in r and "categories" not in r
    assert not (tmp_path / "o" / "art7_category_averages.csv").exists()
    assert "No gap figures" in regreport.render_md(rep)


# ---------- ASM-003 suppression ----------

def test_small_categories_are_suppressed_with_secondary_suppression(tmp_path, caplog):
    rows = org(cats=(("G3", "Finance"), ("G4", "Engineering"), ("G5", "Legal")))
    rows = [w for w in rows if not (w["grade"] == "G5" and w["gender"] == "F")] + \
        [worker(9000, "F", "G5", "Legal", 60000)]  # one woman in Legal
    with caplog.at_level(logging.INFO, logger="assessment.privacy"):
        rep = regpack.run(dataset(tmp_path, rows), tmp_path / "o", "DE", 2026, n_workers=300, as_of=AS_OF)
    r = rules(rep)
    shown = [c["category"] for c in r["EU-9-1-g"]["categories"]]
    assert "G5 / Legal" not in shown and len(shown) == 1 and r["EU-9-1-g"]["suppressed"] == 2  # one more hides her
    log = rep["regulations"][0]["suppression_log"]
    assert any("secondary" in x["reason"] for x in log)
    text = json.dumps(log) + caplog.text
    assert "Legal" not in text and "60000" not in text and "W9000" not in text
    with open(tmp_path / "o" / "art7_category_averages.csv") as f:
        art7 = list(csv.DictReader(f))
    assert len(art7) == 1 and all(int(a["women"]) >= 5 and int(a["men"]) >= 5 for a in art7)
    assert set(art7[0]) == {"category", "n", "women", "men", "avg_base_women", "avg_base_men",
                            "avg_variable_women", "avg_variable_men"}


def test_a_tiny_workforce_reports_nothing_that_points_at_a_person(tmp_path):
    rows = org(n_per_cat=3, cats=(("G3", "Finance"),))
    rep = regpack.run(dataset(tmp_path, rows), tmp_path / "o", "DE", 2026, n_workers=300, as_of=AS_OF)
    for rid, r in rules(rep).items():
        assert r.get("withheld") or r.get("categories") in ([], 0), rid
    assert rep["regulations"][0]["suppression_log"]


def test_the_shared_report_names_no_worker_and_no_pay_amount(tmp_path):
    rows = org()
    rep = regpack.run(dataset(tmp_path, rows), tmp_path / "o", "DE", 2026, n_workers=300, as_of=AS_OF)
    text = (tmp_path / "o" / "regulation_report.json").read_text() + regreport.render_md(rep) + regreport.render_html(rep)
    assert not any(w["id"] in text for w in rows)
    assert not any(f'"{w["base_pay"]}' in text or f" {w['base_pay']} " in text for w in rows)


def test_the_report_leads_with_insights_and_says_why(tmp_path):
    rep = regpack.run(dataset(tmp_path, org()), tmp_path / "o", "DE", 2026, n_workers=300, as_of=AS_OF)
    md = regreport.render_md(rep)
    assert md.index("## Key insights") < md.index("## Rules")
    assert "joint pay assessment" in md and "Why it matters" in md and "Art. 9(1)(g)" in md
    page = regreport.render_html(rep)
    assert page.startswith("<!doctype html>") and "<svg" in page and "prefers-color-scheme:dark" in page


# ---------- review fixes ----------

def test_uk_ordinary_pay_leaves_out_benefits_in_kind(tmp_path):
    rows = org()
    for w in rows:
        if w["gender"] == "M":
            w["benefits_in_kind"] = "20000"
    gb = rules(regpack.run(dataset(tmp_path, rows), tmp_path / "o", "GB", 2026, n_workers=300, as_of=AS_OF), "UK-GPG")
    assert gb["UK-8"]["value"] == pytest.approx(0.1, abs=0.02)


def test_art7_variable_average_is_blank_when_few_received_it(tmp_path):
    rows = org()
    for w in rows:
        if w["gender"] == "F":
            w["bonus"] = "0"
    rows[0]["bonus"] = "7000"  # one woman in the first category is paid a bonus
    rep = regpack.run(dataset(tmp_path, rows), tmp_path / "o", "DE", 2026, n_workers=300, as_of=AS_OF)
    with open(tmp_path / "o" / "art7_category_averages.csv") as f:
        art7 = list(csv.DictReader(f))
    assert all(a["avg_variable_women"] == "" and a["avg_variable_men"] == "" for a in art7)
    assert any("variable pay average" in x["reason"] for x in rep["regulations"][0]["suppression_log"])
    assert "fewer than 5 women" in rules(rep)["EU-9-1-e"]["note"]


def test_other_gender_counts_are_split_and_small_ones_hidden(tmp_path):
    rows = org() + [worker(5000, "non-binary", "G3", "Finance", 50000), worker(5001, "", "G3", "Finance", 50000)]
    rows[0]["gender"] = "F "  # a stray space still reads as a woman
    rep = regpack.run(dataset(tmp_path, rows), tmp_path / "o", "DE", 2026, n_workers=300, as_of=AS_OF)
    reg = rep["regulations"][0]
    assert reg["workers_compared"] == 40
    assert reg["workers_not_compared"] == {"other recorded": "fewer than 5", "not recorded": "fewer than 5"}


def test_a_failed_rerun_removes_the_earlier_art7_file(tmp_path):
    rows = org()
    regpack.run(dataset(tmp_path, rows), tmp_path / "o", "DE", 2026, n_workers=300, as_of=AS_OF)
    assert (tmp_path / "o" / "art7_category_averages.csv").exists()
    for w in rows[:4]:
        w["job_family"] = ""
    regpack.run(dataset(tmp_path, rows, "b.csv"), tmp_path / "o", "DE", 2026, n_workers=300, as_of=AS_OF)
    assert not (tmp_path / "o" / "art7_category_averages.csv").exists()


def test_a_negative_gap_reads_as_above(tmp_path):
    rep = regpack.run(dataset(tmp_path, org(gap=-0.05)), tmp_path / "o", "DE", 2026, n_workers=300, as_of=AS_OF)
    md = regreport.render_md(rep)
    assert "above men's" in md and "-5" not in md.split("## Rules")[0]
