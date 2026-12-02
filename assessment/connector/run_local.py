#!/usr/bin/env python3
"""ASM-023: shape a fetched tenant pull and run the assessment packs on it, offline, inside a private store.

    python3 assessment/connector/run_local.py <store_dir>

<store_dir> is one pull, as stage 2 (assessment-pull.yml) wrote it and fetch_pull.sh unsealed it: extract/*.jsonl,
reads.json, run.json, pull_record.json. This reads the worker extract, shapes it into the engine's rows (shape.py),
runs the people pack and writes everything back under <store_dir> only:

    shaped/people.tsv            the engine's rows (tenant data)
    results/people.json          the pack's results (findings; restricted evidence is hashed)
    results/people_report.md     the same as a report (team annotations from <store_dir>/annotations.json, if any)
    diff_report.md, .json        engine columns that came back empty or as a different type: names and types only
    diff_detail.json             the same with fill counts (tenant numbers: stays here)
    level_map_needed.json        only when a level or rating label holds no number: the labels a level_map.json must map
    snapshot/<id>/               a frozen, hash-checked snapshot of all of it (assessment/snapshots/store.py), kept until
                                 the run file's delete_by date

It makes no network request and prints file names, never a number or a value. <store_dir> must be outside every git
work tree and every public/ folder (the snapshot store's rule); a path inside one is refused before anything is read.
The controls pack is not run: see README.md (it needs security and business process reads this pull does not make).
"""
import datetime as dt
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / 'snapshots'))
import engine  # noqa: E402
import report  # noqa: E402
import shape as shapemod  # noqa: E402
import store as storemod  # noqa: E402

PACKS = HERE.parent / 'packs'
CONTROLS_NOT_RUN = ('the controls pack reads security groups, domain permissions and business process policies; this pull '
                    'reads the worker extract only, so it is not run')


class Refused(Exception):
    pass


def private_dir(path):
    """The store folder of one pull: it exists, and it is outside the repository, any git work tree and any public/
    folder. The rule and its checks are the snapshot store's (store.root)."""
    p = Path(path).expanduser()
    if not p.is_dir():
        raise Refused('the store folder does not exist (fetch the pull first: assessment/connector/fetch_pull.sh)')
    try:
        return storemod.root(str(p))
    except storemod.StoreError as e:
        raise Refused(f'{e}. Tenant data and findings are written only to a private folder that git does not track') from None


def _write(p, text):
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(text)
    return p


def extract_file(store, mapping):
    """The JSONL file of the read the mapping shapes. Its name comes from the read's source (connector.write_extract)."""
    import connector as cx
    p = store / 'extract' / cx.extract_name(mapping['read_source'])
    if not p.is_file():
        raise Refused(f"extract/{p.name} is missing: the pull did not complete the {mapping['read_source']} read")
    return p


def run(store_dir, mapping_path=None, today=None):
    """Shape, run the packs, write the files and the frozen snapshot. Returns the names written (relative to the
    store), in order."""
    store = private_dir(store_dir)
    mapping = shapemod.load_mapping(mapping_path or shapemod.MAPPING)
    raw = shapemod.read_jsonl(extract_file(store, mapping))
    lv = store / 'level_map.json'
    levels = json.loads(lv.read_text()) if lv.is_file() else None
    rows, observed = shapemod.shape(raw, mapping, levels)
    written = []

    def out(rel, text):
        _write(store / rel, text)
        written.append(rel)

    tsv = store / 'shaped' / 'people.tsv'
    tsv.parent.mkdir(mode=0o700, exist_ok=True)
    shapemod.write_tsv(rows, tsv)
    os.chmod(tsv, 0o600)
    written.append('shaped/people.tsv')
    entries = shapemod.diff(observed, mapping)
    out('diff_report.md', shapemod.diff_markdown(entries, mapping))
    out('diff_report.json', json.dumps({'query': shapemod.query(mapping), 'columns': entries}, indent=1) + '\n')
    out('diff_detail.json', json.dumps({'rows': observed['rows'], 'dropped': observed['dropped'], 'columns': {
        c: {k: (sorted(v) if isinstance(v, set) else v) for k, v in o.items()} for c, o in observed['columns'].items()}},
        indent=1) + '\n')
    need = shapemod.unmapped_labels(raw, mapping, levels)
    if need:
        out('level_map_needed.json', json.dumps(need, indent=1) + '\n')

    rec = store / 'pull_record.json'
    as_of = json.loads(rec.read_text())['finished'][:10] if rec.is_file() else (today or dt.date.today()).isoformat()
    status = {'people': 'ok', 'controls': f'not run: {CONTROLS_NOT_RUN}'}
    ann = store / 'annotations.json'   # ASM-024: team annotations, so the team sheets and the board pack use the same
    try:
        anns = json.loads(ann.read_text()) if ann.is_file() else None
        res = engine.run_pack(json.loads((PACKS / 'people.json').read_text()), engine.read_tsv(tsv), as_of, annotations=anns)
        out('results/people.json', json.dumps(res, indent=1) + '\n')
        out('results/people_report.md', report.render(res))
    except Exception as e:  # noqa: BLE001 - the message may hold a tenant value, so it goes to the store, not the screen
        out('results/people.error.txt', f'{type(e).__name__}: {e}\n')
        status['people'] = 'failed'
    out('run_summary.json', json.dumps({'as_of': as_of, 'packs': status, 'files': list(written)}, indent=1) + '\n')

    cfg_path = store / 'run.json'
    cfg = json.loads(cfg_path.read_text()) if cfg_path.is_file() else {}
    name = cfg.get('run_id') or store.name
    try:
        days = (dt.date.fromisoformat(cfg['store']['delete_by']) - storemod._today()).days
    except (KeyError, TypeError, ValueError):
        days = 30
    keep = [store / w for w in written] + [p for p in (rec, ann, store / 'progress.json', store / 'reads.json',
                                                        extract_file(store, mapping)) if p.is_file()]
    snap = storemod.put(storemod.root(str(store / 'snapshot')), name, keep, days=max(days, 1), freeze_now=True,
                        note='tenant pull, shaped and assessed (ASM-023)')
    written.append(f"snapshot/{snap['id']}/")
    return written, status


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        written, status = run(argv[0])
    except Refused as e:
        print(f'REFUSED: {e}', file=sys.stderr)
        return 1
    for w in written:
        print(f'wrote {w}')
    print(f"people pack: {status['people']}")
    print(f"controls pack: {status['controls']}")
    return 0 if status['people'] == 'ok' else 1


if __name__ == '__main__':
    sys.exit(main())
