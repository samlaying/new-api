"""User-group operations."""

from __future__ import annotations

from cli_anything.newapi.utils.newapi_backend import NewApiClient


def list_groups(client: NewApiClient) -> dict:
    """``GET /api/group/`` → array of group-name strings."""
    return client.get("/api/group/")


def group_ratios(client: NewApiClient) -> dict:
    """``GET /api/user/groups`` → ``{name: {ratio, desc}}``."""
    return client.get("/api/user/groups")
