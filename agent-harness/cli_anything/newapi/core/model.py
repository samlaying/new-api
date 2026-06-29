"""Model metadata operations against ``/api/models/*`` (model registry)."""

from __future__ import annotations

from typing import Any

from cli_anything.newapi.utils.newapi_backend import NewApiClient

MODELS_PATH = "/api/models"


def list_models(client: NewApiClient, *, page: int = 1, page_size: int = 10) -> dict:
    return client.get(f"{MODELS_PATH}/", params={"p": page, "page_size": page_size})


def get_model(client: NewApiClient, model_id: int) -> dict:
    return client.get(f"{MODELS_PATH}/{model_id}")


def search_models(client: NewApiClient, keyword: str) -> dict:
    return client.get(f"{MODELS_PATH}/search", params={"keyword": keyword})


def create_model(client: NewApiClient, model: dict, *, dry_run: bool = False) -> dict:
    """``POST /api/models/``. ``model_name`` required."""
    return client.post(f"{MODELS_PATH}/", json_body=model, dry_run=dry_run)


def update_model(
    client: NewApiClient,
    model: dict,
    *,
    status_only: bool = False,
    dry_run: bool = False,
) -> dict:
    params: dict[str, Any] = {}
    if status_only:
        params["status_only"] = "true"
    return client.put(f"{MODELS_PATH}/", json_body=model, params=params or None, dry_run=dry_run)


def delete_model(client: NewApiClient, model_id: int, *, dry_run: bool = False) -> dict:
    return client.delete(f"{MODELS_PATH}/{model_id}", dry_run=dry_run)


def missing_models(client: NewApiClient) -> dict:
    """``GET /api/models/missing`` → list of model-name strings."""
    return client.get(f"{MODELS_PATH}/missing")
