"""Redemption-code operations against ``/api/redemption/*`` (admin)."""

from __future__ import annotations

from cli_anything.newapi.utils.newapi_backend import NewApiClient

REDEMPTION_PATH = "/api/redemption"


def list_redemptions(client: NewApiClient, *, page: int = 1, page_size: int = 10) -> dict:
    return client.get(f"{REDEMPTION_PATH}/", params={"p": page, "page_size": page_size})


def get_redemption(client: NewApiClient, redemption_id: int) -> dict:
    return client.get(f"{REDEMPTION_PATH}/{redemption_id}")


def search_redemptions(client: NewApiClient, keyword: str) -> dict:
    return client.get(f"{REDEMPTION_PATH}/search", params={"keyword": keyword})


def create_redemption(
    client: NewApiClient, redemption: dict, *, dry_run: bool = False
) -> dict:
    """``POST /api/redemption/``. Honored: name (1-20 runes), quota, count
    (1-100), expired_time (0=never). Returns ``data`` = array of generated keys.
    """
    return client.post(f"{REDEMPTION_PATH}/", json_body=redemption, dry_run=dry_run)


def update_redemption(
    client: NewApiClient, redemption: dict, *, dry_run: bool = False
) -> dict:
    return client.put(f"{REDEMPTION_PATH}/", json_body=redemption, dry_run=dry_run)


def delete_redemption(
    client: NewApiClient, redemption_id: int, *, dry_run: bool = False
) -> dict:
    return client.delete(f"{REDEMPTION_PATH}/{redemption_id}", dry_run=dry_run)


def delete_invalid_redemptions(client: NewApiClient, *, dry_run: bool = False) -> dict:
    return client.delete(f"{REDEMPTION_PATH}/invalid", dry_run=dry_run)
