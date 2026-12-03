"""Fail when two migrations in the same folder share a number (blueprint/*/migrations/NNNN_name.sql).

Two pull requests that each pick the next free number pass alone and collide once both merge; this makes the
collision red on the pull request (it runs on the merge with main) or on main, instead of needing a manual queue.
Numbers still come from the Platform register (blueprint/core/migrations/REGISTER.md where it exists).
Standard library only:  python3 .github/scripts/check_migrations.py
"""
import collections, glob, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
bad = []
for folder in sorted(glob.glob(os.path.join(ROOT, 'blueprint', '*', 'migrations'))):
    nums = collections.defaultdict(list)
    for f in sorted(os.listdir(folder)):
        m = re.match(r'(\d{4})_.*\.sql$', f)
        if m:
            nums[m.group(1)].append(f)
    rel = os.path.relpath(folder, ROOT)
    for n, files in sorted(nums.items()):
        if len(files) > 1:
            bad.append(f'{rel}: number {n} is used by {", ".join(files)}')
for b in bad:
    print(f'::error title=Duplicate migration number::{b}. Take the next number from the register and rename.')
print('Migration numbers are unique.' if not bad else f'{len(bad)} duplicate migration number(s).')
sys.exit(1 if bad else 0)
