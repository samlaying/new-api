"""Shared pytest fixtures.

`backend` — a :class:`NewApiClient` backed by an in-process
``httpx.MockTransport`` for unit tests (records every call, default success
envelope).

`newapi_backend` — points E2E tests at an **already-running** new-api instance
(via env vars). Docker is driven from the shell per the project README, not
from Python:

    docker run --name newapi-e2e -d -p 3000:3000 -v "$PWD/data-e2e":/data \\
        calciumion/new-api:latest
    NEW_API_TEST_BASE_URL=http://localhost:3000 NEW_API_TEST_PASSWORD=... \\
        python -m pytest .../test_full_e2e.py

The fixture bootstraps a root access token (setup → login → token) from
``NEW_API_TEST_USERNAME``/``NEW_API_TEST_PASSWORD`` unless an explicit
``NEW_API_TEST_ACCESS_TOKEN`` + ``NEW_API_TEST_USER_ID`` pair is provided.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest

from cli_anything.newapi.core import account
from cli_anything.newapi.utils.newapi_backend import NewApiClient


@dataclass
class Call:
    method: str
    path: str
    params: dict
    body: Any
    headers: dict

    @property
    def auth(self) -> str:
        return self.headers.get("authorization", "")

    @property
    def user_header(self) -> str:
        return self.headers.get("new-api-user", "")


class _Backend:
    def __init__(self) -> None:
        self.calls: list[Call] = []
        self.routes: dict[tuple[str, str], Any] = {}
        self.client = NewApiClient(
            "https://test.local", "tok-secret", 1, transport=httpx.MockTransport(self._handle)
        )

    def route(self, method: str, path: str, *, data: dict | None = None, status: int = 200) -> None:
        payload = data if data is not None else {"success": True, "message": "", "data": None}
        self.routes[(method.upper(), path)] = (status, payload)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        try:
            body = json.loads(request.content) if request.content else None
        except (ValueError, TypeError):
            body = request.content
        self.calls.append(
            Call(
                method=request.method,
                path=request.url.path,
                params=dict(request.url.params),
                body=body,
                headers={k.lower(): v for k, v in request.headers.items()},
            )
        )
        key = (request.method, request.url.path)
        if key in self.routes:
            status, payload = self.routes[key]
            return httpx.Response(status, json=payload)
        return httpx.Response(200, json={"success": True, "message": "", "data": None})

    @property
    def last(self) -> Call:
        return self.calls[-1]


@pytest.fixture
def backend() -> _Backend:
    be = _Backend()
    yield be
    be.client.close()


@pytest.fixture
def isolated_config(tmp_path, monkeypatch):
    cfg_path = tmp_path / "profiles.json"
    monkeypatch.setenv("NEW_API_CONFIG", str(cfg_path))
    for var in ("NEW_API_BASE_URL", "NEW_API_ACCESS_TOKEN", "NEW_API_USER_ID"):
        monkeypatch.delenv(var, raising=False)
    return cfg_path


@pytest.fixture
def tmp_dir(tmp_path):
    return str(tmp_path)


# ── E2E: connect to an already-running new-api (docker driven from shell) ──

@pytest.fixture(scope="session")
def newapi_backend():
    base = os.environ.get("NEW_API_TEST_BASE_URL", "").strip()
    if not base:
        pytest.skip(
            "Set NEW_API_TEST_BASE_URL to a running new-api to run E2E.\n"
            "Start one per the README, e.g.:\n"
            "  docker run --name newapi-e2e -d -p 3000:3000 -v \"$PWD/data-e2e\":/data "
            "calciumion/new-api:latest\n"
            "then: NEW_API_TEST_BASE_URL=http://localhost:3000 NEW_API_TEST_PASSWORD=... pytest"
        )
    base = base.rstrip("/")

    token = os.environ.get("NEW_API_TEST_ACCESS_TOKEN", "").strip()
    uid = os.environ.get("NEW_API_TEST_USER_ID", "").strip()
    if token and uid:
        yield (base, token, uid)
        return

    user = os.environ.get("NEW_API_TEST_USERNAME", "root")
    pwd = os.environ.get("NEW_API_TEST_PASSWORD", "").strip()
    if not pwd:
        pytest.fail(
            "E2E needs NEW_API_TEST_ACCESS_TOKEN + NEW_API_TEST_USER_ID, "
            "or NEW_API_TEST_PASSWORD to bootstrap a token.",
            pytrace=False,
        )
    result = account.bootstrap_root(base, user, pwd, timeout=60)
    yield (base, result.access_token, result.user_id)


@pytest.fixture
def client(newapi_backend):
    base_url, token, user_id = newapi_backend
    c = NewApiClient(base_url, token, user_id, timeout=60)
    yield c
    c.close()
