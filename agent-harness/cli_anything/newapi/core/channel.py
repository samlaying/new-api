"""Channel (AI provider) operations against ``/api/channel/*``.

All routes require ``AdminAuth()`` plus per-route ``authz`` permissions; a root
user (role 100) passes both unconditionally (see NEWAPI.md). The channel
``key`` is omitted from list/get responses and is only available via the
dedicated ``POST /api/channel/:id/key`` route (not wrapped here — sensitive).
"""

from __future__ import annotations

from typing import Any

from cli_anything.newapi.utils.newapi_backend import NewApiClient

CHANNEL_PATH = "/api/channel"


def list_channels(
    client: NewApiClient,
    *,
    page: int = 1,
    page_size: int = 10,
    status: str | None = None,
    type: int | None = None,
    group: str | None = None,
    tag: str | None = None,
) -> dict:
    params: dict[str, Any] = {"p": page, "page_size": page_size}
    if status:
        params["status"] = status
    if type is not None:
        params["type"] = type
    if group:
        params["group"] = group
    if tag:
        params["tag"] = tag
    return client.get(f"{CHANNEL_PATH}/", params=params)


def search_channels(client: NewApiClient, keyword: str) -> dict:
    return client.get(f"{CHANNEL_PATH}/search", params={"keyword": keyword})


def get_channel(client: NewApiClient, channel_id: int) -> dict:
    return client.get(f"{CHANNEL_PATH}/{channel_id}")


def channel_models(client: NewApiClient, *, enabled_only: bool = False) -> dict:
    path = "models_enabled" if enabled_only else "models"
    return client.get(f"{CHANNEL_PATH}/{path}")


def create_channel(
    client: NewApiClient,
    channel: dict,
    *,
    mode: str = "single",
    batch_add_set_key_prefix_2_name: bool = False,
    dry_run: bool = False,
) -> dict:
    """``POST /api/channel/``. ``channel`` is a full channel object.

    ``mode`` is one of ``single`` | ``batch`` | ``multi_to_single`` (required
    server-side). ``channel.key`` must be non-empty.
    """
    body = {
        "mode": mode,
        "channel": channel,
        "batch_add_set_key_prefix_2_name": batch_add_set_key_prefix_2_name,
    }
    return client.post(f"{CHANNEL_PATH}/", json_body=body, dry_run=dry_run)


def update_channel(
    client: NewApiClient,
    channel: dict,
    *,
    multi_key_mode: str | None = None,
    key_mode: str | None = None,
    dry_run: bool = False,
) -> dict:
    """``PUT /api/channel/``. ``status`` is rejected by the server if present."""
    body = dict(channel)
    if multi_key_mode is not None:
        body["multi_key_mode"] = multi_key_mode
    if key_mode is not None:
        body["key_mode"] = key_mode
    return client.put(f"{CHANNEL_PATH}/", json_body=body, dry_run=dry_run)


def set_channel_status(
    client: NewApiClient, channel_id: int, status: int, *, dry_run: bool = False
) -> dict:
    return client.post(
        f"{CHANNEL_PATH}/{channel_id}/status", json_body={"status": status}, dry_run=dry_run
    )


def test_channel(
    client: NewApiClient, channel_id: int, *, model: str | None = None
) -> dict:
    params: dict[str, Any] = {}
    if model:
        params["model"] = model
    # Returns top-level `time` (seconds) and `error_code` on failure.
    return client.get(f"{CHANNEL_PATH}/test/{channel_id}", params=params)


def update_channel_balance(client: NewApiClient, channel_id: int) -> dict:
    # Returns top-level `balance` (USD).
    return client.get(f"{CHANNEL_PATH}/update_balance/{channel_id}")


def copy_channel(
    client: NewApiClient,
    channel_id: int,
    *,
    suffix: str | None = None,
    reset_balance: bool = True,
    dry_run: bool = False,
) -> dict:
    params: dict[str, Any] = {"reset_balance": str(reset_balance).lower()}
    if suffix is not None:
        params["suffix"] = suffix
    return client.post(f"{CHANNEL_PATH}/copy/{channel_id}", params=params, dry_run=dry_run)


def fetch_upstream_models(client: NewApiClient, channel_id: int) -> dict:
    return client.get(f"{CHANNEL_PATH}/fetch_models/{channel_id}")


def delete_channel(client: NewApiClient, channel_id: int, *, dry_run: bool = False) -> dict:
    return client.delete(f"{CHANNEL_PATH}/{channel_id}", dry_run=dry_run)


def delete_channels_batch(
    client: NewApiClient, channel_ids: list[int], *, dry_run: bool = False
) -> dict:
    return client.post(f"{CHANNEL_PATH}/batch", json_body={"ids": channel_ids}, dry_run=dry_run)


def delete_disabled_channels(client: NewApiClient, *, dry_run: bool = False) -> dict:
    return client.delete(f"{CHANNEL_PATH}/disabled", dry_run=dry_run)
