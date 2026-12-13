"""TH-025: every workflow that touches tenant data seals what it uploads, and the Workday secrets stay in the
main-limited tenant environments. Checks every file in .github/workflows, so a new tenant workflow is covered
without being named here."""
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".github/workflows").glob("*.yml"))
TENANT_ENVS = {"tenant-write", "tenant-read"}
TENANT_SECRET = re.compile(r"secrets\.(WORKDAY_\w+|MIGRATE_SETTINGS|TB_INPUT_KEY)")


def _jobs():
    for wf in WORKFLOWS:
        doc = yaml.safe_load(wf.read_text())
        for name, job in (doc.get("jobs") or {}).items():
            env = job.get("environment")
            env = env.get("name") if isinstance(env, dict) else env
            yield wf.name, name, env, job


JOBS = list(_jobs())


def _uploads(job):
    return [(s.get("with") or {}).get("path", "") for s in job.get("steps", [])
            if "actions/upload-artifact" in str(s.get("uses", ""))]


@pytest.mark.parametrize("wf,name,env,job", [j for j in JOBS if j[2] in TENANT_ENVS], ids=lambda x: x if isinstance(x, str) else "")
def test_tenant_jobs_upload_only_sealed_files(wf, name, env, job):
    for path in _uploads(job):
        assert all(p.strip().endswith(".cms") for p in str(path).split("\n") if p.strip()), (wf, name, path)


@pytest.mark.parametrize("wf,name,env,job", JOBS, ids=lambda x: x if isinstance(x, str) else "")
def test_workday_secrets_live_only_in_tenant_environments(wf, name, env, job):
    if TENANT_SECRET.search(yaml.safe_dump(job)):
        assert env in TENANT_ENVS, f"{wf}:{name} reads Workday secrets outside a main-limited tenant environment"


@pytest.mark.parametrize("wf,name,env,job", [j for j in JOBS if j[2] not in TENANT_ENVS and _uploads(j[3])],
                         ids=lambda x: x if isinstance(x, str) else "")
def test_jobs_outside_tenant_environments_hold_no_tenant_credentials(wf, name, env, job):
    # A handoff job (migrate, capture-request, ...) uploads only the pushed request file: it has no Workday secret,
    # so it cannot read the tenant, and nothing it uploads came from one.
    assert not TENANT_SECRET.search(yaml.safe_dump(job)), (wf, name)


def test_every_tenant_workflow_is_seen():
    names = {wf for wf, _, env, _ in JOBS if env in TENANT_ENVS}
    assert {"capture.yml", "tenant-daily.yml", "migrate-run.yml", "assessment-pull.yml"} <= names


def test_seal_key_rotation_is_written_down():
    readme = (ROOT / "timeline/README.md").read_text()
    assert "Rotating the key" in readme and "PRIVATE KEY" not in (ROOT / "timeline/recipient.pem").read_text()
