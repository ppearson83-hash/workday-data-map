"""MAP-032: the public site carries our own column descriptions, never Workday's catalog text."""
import os
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
import catalog_text  # noqa: E402
import summaries  # noqa: E402

PRIVATE = Path(os.environ.get("PIPELINE_SOURCE_DIR") or "/mnt/project-files/pipeline-source") / "workday_core_catalog.xlsx"


def test_no_published_file_carries_catalog_text():
    hits = catalog_text.scan(catalog_text.published_paths(), summaries.load_hashes())
    assert not hits, f"Workday catalog text in published files: {hits[:5]}"


@pytest.mark.parametrize("published", [
    '{"d": "This sentence stands in for one from the catalog."}',
    '{"d": "Hire Date: This sentence stands in for one from the catalog. More text follows"}',
    'export const S = {"about": "This sentence stands in for one from the catalog"};',
    '<span class="desc">Workday: This sentence stands in for one from the catalog.</span>',
    'table_id,description\nx,Note: this sentence stands in for one from the catalog; and more after it',
    '{"d": "joined without a break this sentence stands in for one from the catalog and then more words"}',
    'a|b|this sentence stands in for one from the catalog|c',
])
def test_detector_catches_a_catalog_sentence(tmp_path, published):
    hashes = summaries.Hashes.of(summaries.sentences("This sentence stands in for one from the catalog."))
    probe = tmp_path / ("probe.mjs" if published.startswith("export") else "probe.csv" if published.startswith("table_id") else "probe.json")
    probe.write_text(published)
    assert catalog_text.scan([probe], hashes)


def test_published_list_follows_publish_json():
    paths = {str(p.relative_to(ROOT)) for p in catalog_text.published_paths()}
    for f in ("index.html", "app.js", "explorer/view-tables.js", "data/columns.parquet", "mcp/data/map.json.gz",
              "nl2sql/schema.mjs", "health/catalogue.mjs"):
        assert f in paths


def test_hash_list_is_digests_only():
    lines = [l for l in summaries.HASHES.read_text().splitlines() if l and not l.startswith("#")]
    assert all(len(l.removeprefix("p ")) == 64 and all(c in "0123456789abcdef" for c in l.removeprefix("p ")) for l in lines)
    h = summaries.load_hashes()
    assert len(h) >= 9200 and len(h.prefixes) > 1000 and min(h.lengths) == summaries.MIN_WORDS


def test_every_column_has_a_generated_description():
    cols = pd.read_parquet(ROOT / "data/columns.parquet")
    tabs = pd.read_parquet(ROOT / "data/tables.parquet")
    objects = dict(zip(tabs.table_name, tabs.business_object.astype(str)))
    assert cols.description.notna().all() and (cols.description.str.len() > 10).all()
    sample = cols.sample(200, random_state=7)
    for r in sample.itertuples(index=False):
        want = summaries.summarize(dict(table_name=r.table_name, column_name=r.column_name, field=r.field,
                                        data_type=r.data_type, key=r.key if isinstance(r.key, str) else "",
                                        ref_tables=list(r.ref_tables), column_domains=list(r.column_domains)), objects)
        assert r.description == want


def test_summary_uses_only_facts():
    objects = {"supplier_invoice": "Supplier Invoice", "company": "Company"}
    row = dict(table_name="supplier_invoice", column_name="company", field="Company", data_type="BIGINT",
               key="FK", ref_tables=["company"], column_domains=["Public Reporting Items", "Set Up: Company"])
    assert summaries.summarize(row, objects) == (
        "Company on the Supplier Invoice. Foreign key: points at one Company record. Secured by the Set Up: Company domain.")
    row = dict(table_name="supplier_invoice", column_name="invoice_amount", field="Invoice Amount",
               data_type="DECIMAL(26,6)", key="", ref_tables=[], column_domains=[])
    assert summaries.summarize(row, objects) == "Invoice Amount on the Supplier Invoice, held as a decimal amount."


def test_originals_refuse_the_repository(tmp_path):
    with pytest.raises(SystemExit):
        summaries.originals(tmp_path / "x.xlsx", ROOT / "data" / "catalog_descriptions.json")


@pytest.mark.skipif(not PRIVATE.exists(), reason="private catalog export not mounted (SEC-035)")
def test_against_the_private_export():
    # The hash list matches the export, and no description shows up as a substring in the column data or bundle.
    names = summaries.catalog_names(PRIVATE)
    want = {summaries.digest(s) for d in summaries.read_originals(PRIVATE).values()
            for s in summaries.sentences(d) if s not in names}
    assert want == summaries.load_hashes().full, "rerun: python3 pipeline/summaries.py hashes <private>/workday_core_catalog.xlsx"
    assert not catalog_text.scan(catalog_text.published_paths(), summaries.Hashes(), summaries.read_originals(PRIVATE), names)
