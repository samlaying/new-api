"""System option/settings operations against ``/api/option/*`` (root only).

``GET`` returns an array of ``{key, value}`` (value is always a string; secrets
filtered). ``PUT`` accepts ``{key, value}`` where value may be bool/int/float/
str and is coerced to string server-side. Common keys: ``ModelRatio``,
``CompletionRatio``, ``ModelPrice``, ``GroupRatio``, ``QuotaForInviter``.
"""

from __future__ import annotations

from typing import Any

from cli_anything.newapi.utils.newapi_backend import NewApiClient

OPTION_PATH = "/api/option"


def list_options(client: NewApiClient) -> dict:
    return client.get(f"{OPTION_PATH}/")


def get_option(client: NewApiClient, key: str) -> dict | None:
    """No dedicated single-key endpoint; filter from the full list."""
    envelope = client.get(f"{OPTION_PATH}/")
    data = envelope.get("data") if isinstance(envelope, dict) else None
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("key") == key:
                return {"success": True, "data": item}
    return {"success": True, "data": None}


def set_option(
    client: NewApiClient, key: str, value: Any, *, dry_run: bool = False
) -> dict:
    return client.put(f"{OPTION_PATH}/", json_body={"key": key, "value": value}, dry_run=dry_run)
