"""HTTP backend for the new-api admin REST API.

This is the "real software" engine for this harness: instead of spawning a
desktop app's CLI (``gimp -i``, ``blender --background``), every command calls
the live new-api ``/api/*`` HTTP API through :class:`NewApiClient`.

Auth model (confirmed in ``middleware/auth.go``):
    * ``Authorization`` header carries a system **access token**
      (``users.access_token``, a 29-32 char random string, **not** ``sk-``).
    * ``New-Api-User`` header must carry the token owner's numeric user id
      and must match it exactly.

Response envelope: ``{"success": bool, "message": str, "data": <any>}``.
Some endpoints add top-level fields alongside the envelope (``time``,
``balance``, ``error_code``), so :meth:`NewApiClient.request` returns the
**full** envelope dict; use :meth:`NewApiClient.data` for the ``data`` only.
"""

from __future__ import annotations

from typing import Any

import httpx


class NewApiError(Exception):
    """Raised when the new-api request fails or returns ``success: false``."""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        payload: Any = None,
        method: str | None = None,
        path: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.payload = payload
        self.method = method
        self.path = path

    def __str__(self) -> str:  # pragma: no cover - trivial
        parts = [self.message]
        if self.status is not None:
            parts.append(f"(HTTP {self.status})")
        if self.path:
            parts.append(f"[{self.method} {self.path}]" if self.method else f"[{self.path}]")
        return " ".join(parts)


class NewApiClient:
    """Thin httpx wrapper around the new-api admin API."""

    def __init__(
        self,
        base_url: str,
        access_token: str,
        user_id: int | str,
        *,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not base_url:
            raise ValueError("base_url is required")
        if not access_token:
            raise ValueError("access_token is required")
        if user_id in ("", None):
            raise ValueError("user_id is required")
        self.base_url = base_url.rstrip("/")
        self.user_id = str(user_id)
        self._client = httpx.Client(
            base_url=self.base_url,
            headers={
                "Authorization": str(access_token),
                "New-Api-User": self.user_id,
                "Accept": "application/json",
            },
            timeout=timeout,
            transport=transport,
        )

    # ── lifecycle ────────────────────────────────────────────────────────

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "NewApiClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ── core request ─────────────────────────────────────────────────────

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json_body: Any = None,
        dry_run: bool = False,
    ) -> dict:
        """Perform an API call and return the full response envelope.

        When ``dry_run`` is true, **nothing is sent**: a sentinel envelope is
        returned describing the request that would have been made. Reads never
        set ``dry_run``, so they always execute even under a global
        ``--dry-run``.
        """
        if dry_run:
            return {
                "success": True,
                "dry_run": True,
                "message": "not sent (dry-run)",
                "data": None,
                "request": {
                    "method": method.upper(),
                    "path": path,
                    "params": params or None,
                    "body": json_body,
                },
            }

        response = self._client.request(method, path, params=params, json=json_body)
        return _interpret(response, method=method, path=path)

    # ── convenience verbs ────────────────────────────────────────────────

    def get(self, path: str, **kwargs: Any) -> dict:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> dict:
        return self.request("POST", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> dict:
        return self.request("PUT", path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> dict:
        return self.request("DELETE", path, **kwargs)

    def data(self, method: str, path: str, **kwargs: Any) -> Any:
        """Convenience wrapper returning only ``envelope["data"]``."""
        env = self.request(method, path, **kwargs)
        if isinstance(env, dict):
            return env.get("data")
        return env


def _interpret(response: httpx.Response, *, method: str, path: str) -> dict:
    """Parse an httpx response into the new-api envelope, raising on errors."""
    status = response.status_code
    text = response.text

    # Non-JSON (e.g. HTML error page, empty 5xx body).
    try:
        payload = response.json()
    except Exception as exc:  # noqa: BLE001 - any parse failure is an API error
        snippet = (text or "").strip()[:200]
        raise NewApiError(
            f"Non-JSON response (HTTP {status}): {snippet or '<empty>'}",
            status=status,
            method=method,
            path=path,
        ) from exc

    if not isinstance(payload, dict):
        # Rare: a bare scalar/array body. Wrap so callers stay uniform.
        return {"success": status < 400, "message": "", "data": payload}

    if status >= 400 or payload.get("success") is False:
        message = payload.get("message") or f"Request failed (HTTP {status})"
        raise NewApiError(
            message, status=status, payload=payload, method=method, path=path
        )

    return payload


def dry_run_summary(envelope: dict) -> dict | None:
    """Return the would-be request spec from a dry-run envelope, else None."""
    if isinstance(envelope, dict) and envelope.get("dry_run"):
        return envelope.get("request")
    return None
