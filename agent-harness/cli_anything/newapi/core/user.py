"""User operations against ``/api/user/*`` (admin CRUD, token-authenticated)."""

from __future__ import annotations

from typing import Any

from cli_anything.newapi.utils.newapi_backend import NewApiClient

USER_PATH = "/api/user"


def list_users(client: NewApiClient, *, page: int = 1, page_size: int = 10) -> dict:
    return client.get(f"{USER_PATH}/", params={"p": page, "page_size": page_size})


def get_user(client: NewApiClient, user_id: int) -> dict:
    return client.get(f"{USER_PATH}/{user_id}")


def search_users(client: NewApiClient, keyword: str) -> dict:
    return client.get(f"{USER_PATH}/search", params={"keyword": keyword})


def get_self(client: NewApiClient) -> dict:
    return client.get(f"{USER_PATH}/self")


def create_user(
    client: NewApiClient,
    user: dict,
    *,
    dry_run: bool = False,
) -> dict:
    """``POST /api/user/``. Server honors ``username``/``password`` (required),
    ``display_name`` (defaults to username), ``role`` (< caller's), and
    ``admin_permissions`` (root only). Other fields are ignored on create.
    """
    return client.post(f"{USER_PATH}/", json_body=user, dry_run=dry_run)


def update_user(client: NewApiClient, user: dict, *, dry_run: bool = False) -> dict:
    """``PUT /api/user/``. ``id`` required; ``password`` optional (empty=unchanged)."""
    return client.put(f"{USER_PATH}/", json_body=user, dry_run=dry_run)


def manage_user(
    client: NewApiClient,
    user_id: int,
    action: str,
    *,
    value: int | None = None,
    mode: str | None = None,
    dry_run: bool = False,
) -> dict:
    """``POST /api/user/manage``.

    ``action``: disable | enable | delete | promote | demote | add_quota.
    ``value``/``mode`` only apply to ``add_quota`` (mode: add|subtract|override).
    """
    body: dict[str, Any] = {"id": user_id, "action": action}
    if value is not None:
        body["value"] = value
    if mode is not None:
        body["mode"] = mode
    return client.post(f"{USER_PATH}/manage", json_body=body, dry_run=dry_run)


def delete_user(client: NewApiClient, user_id: int, *, dry_run: bool = False) -> dict:
    return client.delete(f"{USER_PATH}/{user_id}", dry_run=dry_run)
