# TEST.md — cli-anything-newapi

This file is both the **test plan** (written before tests) and the **results
record** (appended after running).

## 1. Test Inventory Plan

| File            | Scope                                   | Planned |
|-----------------|-----------------------------------------|---------|
| `test_core.py`  | Unit tests, no external deps (mock HTTP)| ~36     |
| `test_full_e2e.py` | Real docker new-api backend + CLI subprocess | ~18  |

## 2. Unit Test Plan (`test_core.py`)

Synthetic data against an in-process `httpx.MockTransport` (the `_Backend`
fixture in `conftest.py`). No network, no docker, deterministic.

**Backend (`utils/newapi_backend.py`)**
- Auth headers attached: `Authorization` + `New-Api-User` on every call.
- `get`/`post`/`put`/`delete` return the full envelope; `data()` returns `data`.
- `success:false` envelope → `NewApiError` carrying message/method/path.
- HTTP 5xx and non-JSON bodies → `NewApiError`.
- `dry_run=True` → sentinel envelope, **zero** requests recorded.
- Constructor rejects missing base_url/token/user_id.

**Connection (`core/connection.py`)**
- Profile upsert/save/load round-trip; `_locked_save_json` creates the file.
- Resolution precedence: flags > profile > env; raises when nothing set.
- `mask_token`.

**Output (`utils/output.py`)**
- `--json` dumps the raw envelope; table mode prints headers + rows.
- Dry-run sentinel renders as a DRY-RUN summary.

**Domain modules (assert exact method/path/params/body)**
- Channel: list/get/search/create/update/status/test/balance/copy/delete/delete-batch.
- User: list/create/manage(action,value,mode)/delete.
- Token: list/create/key(POST /:id/key)/delete-batch.
- Log: list(filters)/self(drops username+channel)/stat.
- Model: list/create/missing.
- Option: list/set(body {key,value})/get(filter).
- Redemption: create(body name/quota/count).
- Group: list/ratio.
- Account: `bootstrap_root` posts setup→login→token sequence on a mock; `server_status`.

## 3. E2E Plan (`test_full_e2e.py`)

Driven by `conftest.py::docker_newapi`: a disposable `calciumion/new-api:latest`
+ postgres + redis via `docker-compose.e2e.yml`, bootstrapped to a root access
token (setup → login → token). No graceful degradation — the suite errors if
docker is absent.

**Real-backend workflows** (each verified by re-fetch / returned ids):
- Channel: create → list → get → test → balance → copy → delete.
- User: create → get → manage(disable) → delete.
- Token: create → list → key(full sk-) → delete.
- Redemption: create(returns keys) → list → delete.
- Log: list / stat (after generating one relay log where feasible).
- Model: list / missing.
- Option: set + get round-trip.
- Group: list / ratio.

**CLI subprocess** (`TestCLISubprocess`, `_resolve_cli("cli-anything-newapi")`,
no hardcoded path/cwd): `--help`, `--version`, `--json status server`,
`--json status whoami`, `--json channel list`, and a full create→list→delete
workflow. Run with `CLI_ANYTHING_FORCE_INSTALLED=1`.

## 4. Realistic Workflow Scenarios

1. **Provider onboarding**: add a channel (type/key/models) → test it → check
   balance → enable. Verified by `GET /api/channel/:id` status + `test` time.
2. **Key issuance**: create a user → create a token → fetch its full `sk-` key.
   Verified the key starts with `sk-` and matches on re-fetch.
3. **Observability**: after traffic, `log stat` returns `{quota,rpm,tpm}` and
   `log list` returns matching entries.
4. **Pricing tweak**: `option set ModelPrice '{"gpt-4o-mini":0.00015}'` then
   `option get ModelPrice` reflects the change.

---

## 5. Test Results

_(Appended after running — see the "Results" section below.)_
