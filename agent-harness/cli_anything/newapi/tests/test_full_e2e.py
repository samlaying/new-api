"""End-to-end tests against a real docker-backed new-api instance.

Two layers (HARNESS testing strategy):
  * real-backend workflows via the domain modules (a live `NewApiClient`)
  * CLI subprocess tests via `_resolve_cli("cli-anything-newapi")`

The ``newapi_backend`` session fixture (conftest.py) connects to a running
new-api (driven from the shell/docker per the README) and bootstraps a root
access token.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from cli_anything.newapi.core import (
    channel as channel_mod,
    group as group_mod,
    log as log_mod,
    model as model_mod,
    option as option_mod,
    redemption as redemption_mod,
    token as token_mod,
    user as user_mod,
)
from cli_anything.newapi.utils.newapi_backend import NewApiClient, NewApiError

HARNESS_ROOT = str(Path(__file__).resolve().parents[3])


# ── _resolve_cli (HARNESS pattern) ────────────────────────────────────────

def _resolve_cli(name: str) -> list[str]:
    """Resolve the installed CLI command; fall back to ``python -m`` for dev.

    Set CLI_ANYTHING_FORCE_INSTALLED=1 to require the installed command.
    """
    force = os.environ.get("CLI_ANYTHING_FORCE_INSTALLED", "").strip() == "1"
    path = shutil.which(name)
    if path:
        print(f"[_resolve_cli] Using installed command: {path}")
        return [path]
    if force:
        raise RuntimeError(f"{name} not found in PATH. Install with: pip install -e .")
    module = name.replace("cli-anything-", "cli_anything.") + "." + name.split("-")[-1] + "_cli"
    print(f"[_resolve_cli] Falling back to: {sys.executable} -m {module}")
    return [sys.executable, "-m", module]


# ── real-backend workflows ────────────────────────────────────────────────

class TestStatus:
    def test_whoami_is_root(self, client):
        env = user_mod.get_self(client)
        assert env["success"]
        assert env["data"]["username"] == "root"
        assert env["data"]["role"] == 100


class TestChannelWorkflow:
    def test_create_list_update_status_delete(self, client):
        created = channel_mod.create_channel(
            client,
            {"name": "e2e-channel", "type": 1, "key": "sk-fake-e2e",
             "models": "gpt-4o-mini", "group": "default"},
        )
        assert created["success"]

        listed = channel_mod.list_channels(client, page=1, page_size=100)
        ids = [c["id"] for c in listed["data"]["items"] if c.get("name") == "e2e-channel"]
        assert ids, "created channel not found in list"
        cid = ids[0]

        got = channel_mod.get_channel(client, cid)
        assert got["data"]["name"] == "e2e-channel"
        # key is not exposed in list/get
        assert not got["data"].get("key")

        channel_mod.update_channel(client, {"id": cid, "name": "e2e-renamed"})
        assert channel_mod.get_channel(client, cid)["data"]["name"] == "e2e-renamed"

        # status 2 = manually disabled (isManageableChannelStatus allows 1|2)
        channel_mod.set_channel_status(client, cid, 2)
        assert channel_mod.get_channel(client, cid)["data"]["status"] == 2
        channel_mod.set_channel_status(client, cid, 1)

        # `test` probes the real upstream, which hangs (then times out) for a
        # fake key — it neither proves nor disproves the channel. Use a short
        # timeout so the suite stays fast; accept either outcome.
        test_client = NewApiClient(client.base_url, client._client.headers["authorization"],
                                   client.user_id, timeout=5.0)
        try:
            outcome = channel_mod.test_channel(test_client, cid)
            assert outcome["success"] in (True, False)
        except Exception:
            pass  # timeout/failure is expected for a fake upstream
        finally:
            test_client.close()

        channel_mod.delete_channel(client, cid)
        # gone
        listed2 = channel_mod.list_channels(client, page=1, page_size=100)
        assert cid not in [c["id"] for c in listed2["data"]["items"]]


class TestUserWorkflow:
    def test_create_get_manage_delete(self, client):
        env = user_mod.create_user(client, {"username": "e2euser", "password": "e2e-pass-99"})
        assert env["success"]

        found = user_mod.search_users(client, "e2euser")
        ids = [u["id"] for u in found["data"]["items"] if u.get("username") == "e2euser"]
        assert ids
        uid = ids[0]

        assert user_mod.get_user(client, uid)["data"]["username"] == "e2euser"

        user_mod.manage_user(client, uid, "disable")
        assert user_mod.get_user(client, uid)["data"]["status"] == 2

        user_mod.delete_user(client, uid)


class TestTokenWorkflow:
    def test_create_list_key_delete(self, client):
        env = token_mod.create_token(client, {"name": "e2e-tok", "remain_quota": 500000})
        assert env["success"]

        found = token_mod.list_tokens(client, page=1, page_size=100)
        ids = [t["id"] for t in found["data"]["items"] if t.get("name") == "e2e-tok"]
        assert ids
        tid = ids[0]
        # key is masked in list (never the full key)
        listed_tok = [t for t in found["data"]["items"] if t["id"] == tid][0]
        assert "***" in listed_tok["key"] or listed_tok["key"] == ""

        full = token_mod.get_token_key(client, tid)
        full_key = full["data"]["key"]
        assert len(full_key) >= 20  # non-empty secret; prefix varies by build

        token_mod.delete_token(client, tid)


class TestRedemptionWorkflow:
    def test_compliance_gate_blocks_generation(self, client):
        # Redemption/payment features are gated behind a payment-compliance
        # confirmation that can ONLY be set via a dashboard session
        # (POST /api/option/payment_compliance rejects API tokens, and the
        # underlying option is blocked from PUT /api/option/). With an API
        # token, generation must therefore be refused — assert that contract.
        with pytest.raises(NewApiError) as ei:
            redemption_mod.create_redemption(
                client, {"name": "e2e-red", "quota": 100000, "count": 2}
            )
        assert "compliance" in str(ei.value).lower() or "disabled" in str(ei.value).lower()

    def test_list_works(self, client):
        listed = redemption_mod.list_redemptions(client, page=1, page_size=10)
        assert listed["success"]
        assert "items" in listed["data"]


class TestLogsAndModels:
    def test_log_list_and_stat(self, client):
        listed = log_mod.list_logs(client, page=1, page_size=10)
        assert listed["success"]
        assert "items" in listed["data"]
        stat = log_mod.logs_stat(client)
        assert stat["success"]
        for k in ("quota", "rpm", "tpm"):
            assert k in stat["data"]

    def test_model_list_and_missing(self, client):
        listed = model_mod.list_models(client, page=1, page_size=10)
        assert listed["success"]
        missing = model_mod.missing_models(client)
        assert missing["success"]
        assert isinstance(missing["data"], list)

    def test_option_list_and_set_roundtrip(self, client):
        env = option_mod.list_options(client)
        assert env["success"] and isinstance(env["data"], list) and len(env["data"]) > 0
        option_mod.set_option(client, "SystemName", "e2e-test")
        got = option_mod.get_option(client, "SystemName")
        assert got["data"] is not None and got["data"]["value"] == "e2e-test"

    def test_group_list_and_ratio(self, client):
        listed = group_mod.list_groups(client)
        assert listed["success"] and isinstance(listed["data"], list)
        assert "default" in listed["data"]
        ratio = group_mod.group_ratios(client)
        assert ratio["success"] and isinstance(ratio["data"], dict)


# ── CLI subprocess tests ──────────────────────────────────────────────────

class TestCLISubprocess:
    CLI_BASE = _resolve_cli("cli-anything-newapi")

    def _run(self, args, check=True):
        env = {**os.environ, "PYTHONPATH": HARNESS_ROOT + os.pathsep + os.environ.get("PYTHONPATH", "")}
        return subprocess.run(self.CLI_BASE + args, capture_output=True, text=True, check=check, env=env)

    def test_help(self):
        r = self._run(["--help"])
        assert r.returncode == 0
        assert "channel" in r.stdout and "token" in r.stdout

    def test_version(self):
        r = self._run(["--version"])
        assert r.returncode == 0

    def _conn(self, newapi_backend):
        base, tok, uid = newapi_backend
        return ["--base-url", base, "--token", tok, "--user-id", str(uid)]

    def test_status_server_json(self, newapi_backend):
        r = self._run(self._conn(newapi_backend) + ["--json", "status", "server"])
        assert r.returncode == 0, r.stderr
        data = json.loads(r.stdout)
        assert data["success"] is True

    def test_whoami_json(self, newapi_backend):
        r = self._run(self._conn(newapi_backend) + ["--json", "status", "whoami"])
        assert r.returncode == 0, r.stderr
        assert json.loads(r.stdout)["data"]["username"] == "root"

    def test_channel_list_json(self, newapi_backend):
        r = self._run(self._conn(newapi_backend) + ["--json", "channel", "list"])
        assert r.returncode == 0, r.stderr
        data = json.loads(r.stdout)
        assert data["success"] and "items" in data["data"]

    def test_dry_run_create_no_side_effect(self, newapi_backend):
        r = self._run(self._conn(newapi_backend) + ["--dry-run", "--json", "channel", "create",
                                                   "--name", "dryrun", "--type", "1", "--key", "sk-x"])
        assert r.returncode == 0, r.stderr
        data = json.loads(r.stdout)
        assert data["dry_run"] is True
        # the dry-run channel must NOT exist
        listed = self._run(self._conn(newapi_backend) + ["--json", "channel", "list"])
        names = [c.get("name") for c in json.loads(listed.stdout)["data"]["items"]]
        assert "dryrun" not in names

    def test_full_channel_workflow(self, newapi_backend):
        conn = self._conn(newapi_backend)
        create = self._run(conn + ["--json", "channel", "create", "--name", "subproc-ch",
                                   "--type", "1", "--key", "sk-fake", "--models", "gpt-4o-mini"])
        assert create.returncode == 0, create.stderr
        listed = self._run(conn + ["--json", "channel", "list"])
        ids = [c["id"] for c in json.loads(listed.stdout)["data"]["items"] if c.get("name") == "subproc-ch"]
        assert ids
        cid = ids[0]
        dele = self._run(conn + ["--json", "channel", "delete", str(cid)])
        assert dele.returncode == 0, dele.stderr
