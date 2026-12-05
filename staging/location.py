"""INT-023: where a staging run may live, and the private staging store.

A staging run built from tenant data is tenant data (SEC-003). It is kept in the private snapshot store's folder
(ASM-005, WDMAP_SNAPSHOT_DIR), under staging/<run id>, and never inside this repository, any git work tree or a
public/ folder. Every writer and reader of a run calls require_private_run(); a run whose every schema source starts
with "synthetic:" (the fixtures and the engine examples) may live anywhere, since it holds no tenant data.

    python3 -m staging.location store-dir <run id>      prints <WDMAP_SNAPSHOT_DIR>/staging/<run id>, creating it 0700
    python3 -m staging.location check <run dir>         exits 1 if the run is tenant data in a place it must not be
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('snapshot_store', ROOT / 'assessment' / 'snapshots' / 'store.py')
store = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(store)

SYNTHETIC = 'synthetic:'
RUN_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,80}')


class LocationError(Exception):
    pass


def synthetic(sources) -> bool:
    """True only when there is at least one source and every one is marked synthetic."""
    sources = [s for s in sources]
    return bool(sources) and all(isinstance(s, str) and s.startswith(SYNTHETIC) for s in sources)


def manifest_sources(run_dir) -> list:
    p = Path(run_dir) / 'manifest.json'
    if not p.exists():
        return []
    m = json.loads(p.read_text())
    return [s.get('source') for s in (m.get('schemas') or {}).values()]


# MIGRATION RULE MIG-12 (migrate/PLAYBOOK.md)
def require_private(path, sources) -> Path:
    """The folder a run is written to or read from. Tenant runs must be private; synthetic runs may be anywhere."""
    if synthetic(sources):
        return Path(path).expanduser().resolve()
    try:
        return store.check_private(path)
    except store.StoreError as e:
        raise LocationError(f'a staging run from tenant data must stay in the private store (ASM-005): {e}') from None


def require_private_run(run_dir) -> Path:
    """Check an existing run by its own manifest: a run that does not say it is synthetic is treated as tenant data."""
    return require_private(run_dir, manifest_sources(run_dir))


def store_dir(run_id: str) -> Path:
    """<WDMAP_SNAPSHOT_DIR>/staging/<run id>: the one place a tenant staging run is kept."""
    if not RUN_ID.fullmatch(run_id or ''):
        raise LocationError(f'bad run id {run_id!r}')
    try:
        root = store.root()
    except store.StoreError as e:
        raise LocationError(str(e)) from None
    d = root / 'staging' / run_id
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(root / 'staging', 0o700)
    os.chmod(d, 0o700)
    return d


def main(argv):
    try:
        if len(argv) == 2 and argv[0] == 'store-dir':
            print(store_dir(argv[1]))
            return 0
        if len(argv) == 2 and argv[0] == 'check':
            require_private_run(argv[1])
            return 0
    except LocationError as e:
        print(f'staging: {e}', file=sys.stderr)
        return 1
    print(__doc__.strip().splitlines()[-2].strip() + '\n' + __doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
