"""Best-effort command history + reversible undo.

new-api mutations are applied to a live server immediately, so there is no
file-backed "project" to auto-save (the durable state is the connection profile,
handled in ``core/connection.py``). What this module provides instead:

* an append-only command history (handy in the REPL, and an audit trail), and
* a **best-effort** undo that reverses the last *reversible* operation.

Reversibility is limited and honest: ``create`` ↔ ``delete`` is reversible for
channel/user/token/model/redemption (we stored the returned/new id); status
toggles are reversible. Operations without a safe inverse (test, balance,
copy, option set, manage promote/demote, …) are recorded but cannot be undone.
True transactional undo is impossible against a multi-side-effect server.
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable

from cli_anything.newapi.core.connection import _locked_save_json, default_config_path


def _history_path() -> str:
    return str(os.path.dirname(os.path.abspath(default_config_path())) / "history.json")


def load_history() -> list[dict]:
    try:
        with open(_history_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return []


def save_history(entries: list[dict]) -> None:
    # Keep the trail bounded.
    _locked_save_json(_history_path(), entries[-500:], indent=2, ensure_ascii=False)


# Inverse kinds the undo machinery knows how to apply.
_INVERSE_FACTORIES: dict[str, Callable[..., dict]] = {}


def register_inverse(kind: str, apply_fn: Callable[..., dict]) -> None:
    _INVERSE_FACTORIES[kind] = apply_fn


def record(command: str, *, inverse: dict | None = None) -> None:
    entries = load_history()
    entries.append({"command": command, "inverse": inverse})
    save_history(entries)


def apply_undo(client) -> dict | None:
    """Apply the most recent reversible inverse. Returns the inverse envelope."""
    entries = load_history()
    while entries:
        last = entries.pop()
        inv = last.get("inverse")
        if inv and inv.get("kind") in _INVERSE_FACTORIES:
            save_history(entries)
            factory = _INVERSE_FACTORIES[inv["kind"]]
            return factory(client, **{k: v for k, v in inv.items() if k != "kind"})
        # non-reversible: keep scanning back (history already popped)
        continue
    save_history(entries)
    return None
