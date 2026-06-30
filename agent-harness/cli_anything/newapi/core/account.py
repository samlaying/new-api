"""Account bootstrap — take a fresh new-api instance to a usable access token.

These flows are **not** token-authenticated; they are the path to *obtaining* a
token. They use a cookie-aware ``httpx.Client`` because ``POST /api/user/login``
sets the session cookie that ``GET /api/user/token`` must present.

Sequence (confirmed in controller/setup.go + controller/user.go):
    1. ``GET  /api/setup``            → data.root_init tells if a root exists
    2. ``POST /api/setup``            → creates root (id=1) if none; NO session set
    3. ``POST /api/user/login``       → sets session cookie; returns data.id
    4. ``GET  /api/user/token``       → (cookie + New-Api-User) returns token string
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx


@dataclass
class BootstrapResult:
    access_token: str
    user_id: int
    username: str
    created_root: bool


def _check(response: httpx.Response, what: str) -> dict:
    if response.status_code >= 400:
        raise RuntimeError(
            f"{what} failed: HTTP {response.status_code}: {response.text[:200]}"
        )
    try:
        payload = response.json()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"{what}: non-JSON response: {response.text[:200]}") from exc
    if isinstance(payload, dict) and payload.get("success") is False:
        raise RuntimeError(f"{what} failed: {payload.get('message') or payload}")
    return payload


def server_status(base_url: str, *, timeout: float = 30.0) -> dict:
    """``GET /api/status`` (public) → server info (version, etc.)."""
    with httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout) as c:
        return _check(c.get("/api/status"), "server status").get("data") or {}


def instance_status(base_url: str, *, timeout: float = 30.0) -> dict:
    """``GET /api/setup`` → {status, root_init, database_type}."""
    with httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout) as c:
        return _check(c.get("/api/setup"), "setup status").get("data") or {}


def bootstrap_root(
    base_url: str,
    username: str,
    password: str,
    *,
    timeout: float = 30.0,
) -> BootstrapResult:
    """Create the root user (if needed), log in, and obtain an access token."""
    if not username or len(username) > 12:
        raise ValueError("username must be 1-12 chars (new-api root constraint)")
    if len(password) < 8:
        raise ValueError("password must be >= 8 chars")

    with httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout) as c:
        status = _check(c.get("/api/setup"), "check setup").get("data") or {}
        # Gate on `status` (constant.Setup), the same flag PostSetup checks.
        # `root_init` can lag (stays false) even after a successful setup, so it
        # is not a reliable signal for re-runs.
        already_setup = bool(status.get("status"))
        created_root = not already_setup

        if created_root:
            _check(
                c.post(
                    "/api/setup",
                    json={
                        "username": username,
                        "password": password,
                        "confirmPassword": password,
                    },
                ),
                "create root user",
            )

        login = _check(
            c.post("/api/user/login", json={"username": username, "password": password}),
            "login",
        )
        data = login.get("data") or {}
        user_id = data.get("id")
        if user_id is None:
            raise RuntimeError(f"login response missing user id: {login}")

        token_resp = _check(
            c.get("/api/user/token", headers={"New-Api-User": str(user_id)}),
            "generate access token",
        )
        token = token_resp.get("data")
        if not isinstance(token, str):
            raise RuntimeError(f"token response missing token string: {token_resp}")

    return BootstrapResult(access_token=token, user_id=int(user_id), username=username, created_root=created_root)
