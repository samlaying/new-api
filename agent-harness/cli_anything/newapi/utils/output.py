"""Output rendering — ``--json`` for agents, ReplSkin tables for humans.

Every command funnels its result through one of the ``render_*`` helpers so the
two output modes stay consistent. In ``--json`` mode the raw new-api envelope is
emitted verbatim (agents want the unparsed contract). Otherwise results are
rendered as ReplSkin tables / status blocks.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Iterable

from cli_anything.newapi.utils.newapi_backend import dry_run_summary


def emit_json(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def dig(obj: Any, path: str, default: Any = "") -> Any:
    """Fetch a (possibly dotted) key path from a dict, returning ``default``."""
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return default
    return cur


def _stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _maybe_dry_run(envelope: dict, skin) -> bool:
    """Render a dry-run sentinel. Returns True if handled."""
    req = dry_run_summary(envelope)
    if not req:
        return False
    skin.warning(f"DRY-RUN — would {req.get('method')} {req.get('path')}")
    if req.get("params"):
        skin.status("params", json.dumps(req["params"], ensure_ascii=False))
    if req.get("body") is not None:
        skin.status("body", json.dumps(req["body"], ensure_ascii=False, default=str))
    return True


# Column = (item_key_path, header). A third element may be a transform callable.
Column = tuple[str, str]


def render_list(
    envelope: dict,
    *,
    json_mode: bool,
    skin,
    columns: list[Column],
    title: str = "",
    empty_note: str = "(no rows)",
) -> None:
    """Render a paginated/list envelope as a table (or raw JSON)."""
    if json_mode:
        emit_json(envelope)
        return
    if _maybe_dry_run(envelope, skin):
        return

    data = envelope.get("data") if isinstance(envelope, dict) else None
    items: Iterable
    total = None
    if isinstance(data, dict):
        items = data.get("items") or []
        total = data.get("total")
        page, page_size = data.get("page"), data.get("page_size")
    elif isinstance(data, list):
        items = data
        total = len(data)
        page = page_size = None
    else:
        items = []
        page = page_size = None

    items = list(items)
    if title:
        skin.section(title)

    meta_bits = []
    if total is not None:
        meta_bits.append(f"{total} total")
    if page is not None and page_size is not None:
        meta_bits.append(f"page {page}/{page_size}")
    if meta_bits:
        skin.info(" · ".join(meta_bits))

    if not items:
        skin.info(empty_note)
        return

    headers = [h for _, h in columns]
    rows = [[_stringify(dig(it, k)) for k, _ in columns] for it in items]
    skin.table(headers, rows)


def render_single(
    envelope: dict,
    *,
    json_mode: bool,
    skin,
    fields: list[Column],
    title: str = "",
) -> None:
    """Render a single object envelope as key/value status lines."""
    if json_mode:
        emit_json(envelope)
        return
    if _maybe_dry_run(envelope, skin):
        return

    data = envelope.get("data") if isinstance(envelope, dict) else envelope
    if title:
        skin.section(title)
    for key_path, label in fields:
        skin.status(label, _stringify(dig(data, key_path)))


def render_message(envelope: dict, *, json_mode: bool, skin, ok: str = "Done") -> None:
    """Render a bare success envelope (no meaningful data)."""
    if json_mode:
        emit_json(envelope)
        return
    if _maybe_dry_run(envelope, skin):
        return
    msg = envelope.get("message") if isinstance(envelope, dict) else ""
    skin.success(msg or ok)


def render_raw(envelope: dict, *, json_mode: bool, skin) -> None:
    """Render an arbitrary envelope; JSON dumps it, else a compact status view."""
    if json_mode:
        emit_json(envelope)
        return
    if _maybe_dry_run(envelope, skin):
        return
    data = envelope.get("data") if isinstance(envelope, dict) else envelope
    if isinstance(data, (dict, list)):
        emit_json(envelope)
    else:
        msg = envelope.get("message") if isinstance(envelope, dict) else ""
        skin.success(msg or "Done")
