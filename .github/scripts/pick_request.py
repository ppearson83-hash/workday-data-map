#!/usr/bin/env python3
"""SEC-032, SEC-034: the request a workflow_dispatch of a stage 1 workflow hands over (tenant-build-request,
capture-request, assessment-pull-request).

Usage: pick_request.py <request folder>, one of FOLDERS, in the branch checkout (fetch-depth 0). Reads the dispatched
branch from BRANCH and the requested path from REQUEST (env vars, never interpolated into a run: line).
Prints the request path, or nothing on main (a dispatch on main finds nothing and stops), or exits 1 with a reason.
The path must match <folder>/NNNN-name.json exactly (so no "..", no absolute path, one file), and must be a file
the branch ADDS relative to origin/main: a modified file, a file already on main, or one the branch does not have is refused.
Why dispatch at all: pushes from cloud sessions sometimes start no workflow (seen 2026-12-02), so a person or session
with write access can start stage 1 by hand. Stage 2 still runs main's code and re-checks the request (handoff.py).
"""
import os
import re
import subprocess
import sys

FOLDERS = {"tenantbuild/requests", "capture/requests", "assessment/pull_requests"}


class Refused(Exception):
    pass


def added_on_branch(folder, cwd=None):
    out = subprocess.run(["git", "diff", "--name-only", "--find-renames", "--diff-filter=A", "origin/main...HEAD", "--",
                          f"{folder}/"], cwd=cwd, check=True, capture_output=True, text=True).stdout
    return set(out.split())


def pick(folder, branch, request, cwd=None):
    folder = folder.rstrip("/")
    if folder not in FOLDERS:
        raise Refused("unknown request folder")
    if branch == "main":
        return ""
    if not re.fullmatch(re.escape(folder) + r"/[0-9]{4}-[a-z0-9-]+\.json", request or ""):
        raise Refused(f"the request must be one path like {folder}/NNNN-name.json")
    if request not in added_on_branch(folder, cwd):   # a rename shows as R, not A, so it is refused too
        raise Refused("the request must be a file this branch adds relative to main (not modified, not renamed)")
    on_main = subprocess.run(["git", "cat-file", "-e", f"origin/main:{request}"], cwd=cwd, capture_output=True)
    if on_main.returncode == 0:   # a squash-merged branch's request still diffs as added from the merge-base
        raise Refused("the request is already on main, so it has run")
    return request


if __name__ == "__main__":
    try:
        print(pick(sys.argv[1], os.environ.get("BRANCH", ""), os.environ.get("REQUEST", "")))
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        sys.exit(1)
