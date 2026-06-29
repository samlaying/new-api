"""API token (``sk-`` key) operations against ``/api/token/*``.

Keys are **masked** in list/get responses; the full key is only returned by the
dedicated ``POST /api/token/:id/key`` route (``get_token_key`` below).
"""

from __future__ import annotations

from typing import Any

from cli_anything.newapi.utils.newapi_backend import NewApiClient

TOKEN_PATH = "/api/token"


def list_tokens(client: NewApiClient, *, page: int = 1, page_size: int = 10) -> dict:
    return client.get(f"{TOKEN_PATH}/", params={"p": page, "page_size": page_size})


def get_token(client: NewApiClient, token_id: int) -> dict:
    return client.get(f"{TOKEN_PATH}/{token_id}")


def search_tokens(client: NewApiClient, keyword: str) -> dict:
    return client.get(f"{TOKEN_PATH}/search", params={"keyword": keyword})


def create_token(client: NewApiClient, token: dict, *, dry_run: bool = False) -> dict:
    """``POST /api/token/``. Honored fields: name (<=50), expired_time,
    remain_quota, unlimited_quota, model_limits_enabled, model_limits,
    allow_ips, group, cross_group_retry. Server generates the key.
    """
    return client.post(f"{TOKEN_PATH}/", json_body=token, dry_run=dry_run)


def update_token(
    client: NewApiClient,
    token: dict,
    *,
    status_only: bool = False,
    dry_run: bool = False,
) -> dict:
    params: dict[str, Any] = {}
    if status_only:
        params["status_only"] = "true"
    return client.put(f"{TOKEN_PATH}/", json_body=token, params=params or None, dry_run=dry_run)


def delete_token(client: NewApiClient, token_id: int, *, dry_run: bool = False) -> dict:
    return client.delete(f"{TOKEN_PATH}/{token_id}", dry_run=dry_run)


def delete_tokens_batch(
    client: NewApiClient, token_ids: list[int], *, dry_run: bool = False
) -> dict:
    return client.post(f"{TOKEN_PATH}/batch", json_body={"ids": token_ids}, dry_run=dry_run)


def get_token_key(client: NewApiClient, token_id: int) -> dict:
    """``POST /api/token/:id/key`` → ``{key: "<full sk- key>"}``."""
    return client.post(f"{TOKEN_PATH}/{token_id}/key")


def get_token_keys_batch(client: NewApiClient, token_ids: list[int]) -> dict:
    """``POST /api/token/batch/keys`` → ``{keys: {id: full_key}}``."""
    return client.post(f"{TOKEN_PATH}/batch/keys", json_body={"ids": token_ids})
