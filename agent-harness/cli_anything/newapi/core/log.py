"""Request log & usage stat operations against ``/api/log/*``."""

from __future__ import annotations

from typing import Any

from cli_anything.newapi.utils.newapi_backend import NewApiClient

LOG_PATH = "/api/log"


def _filters(
    *,
    type: int | None = None,
    start_timestamp: int | None = None,
    end_timestamp: int | None = None,
    username: str | None = None,
    token_name: str | None = None,
    model_name: str | None = None,
    channel: int | None = None,
    group: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if type is not None:
        params["type"] = type
    if start_timestamp is not None:
        params["start_timestamp"] = start_timestamp
    if end_timestamp is not None:
        params["end_timestamp"] = end_timestamp
    if username:
        params["username"] = username
    if token_name:
        params["token_name"] = token_name
    if model_name:
        params["model_name"] = model_name
    if channel is not None:
        params["channel"] = channel
    if group:
        params["group"] = group
    if request_id:
        params["request_id"] = request_id
    return params


def list_logs(
    client: NewApiClient,
    *,
    page: int = 1,
    page_size: int = 10,
    **filters: Any,
) -> dict:
    params = {"p": page, "page_size": page_size, **_filters(**filters)}
    return client.get(f"{LOG_PATH}/", params=params)


def list_self_logs(
    client: NewApiClient,
    *,
    page: int = 1,
    page_size: int = 10,
    **filters: Any,
) -> dict:
    # /api/log/self ignores username/channel (uses caller's id).
    filters.pop("username", None)
    filters.pop("channel", None)
    params = {"p": page, "page_size": page_size, **_filters(**filters)}
    return client.get(f"{LOG_PATH}/self", params=params)


def logs_stat(client: NewApiClient, **filters: Any) -> dict:
    """``GET /api/log/stat`` → ``{quota, rpm, tpm}``."""
    return client.get(f"{LOG_PATH}/stat", params=_filters(**filters))
