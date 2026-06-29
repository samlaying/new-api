"""Connection profiles — the "project" layer for this harness.

new-api has no on-disk project file like a GIMP ``.xcf``; the durable state an
agent reuses between commands is *which server to talk to and how to authenticate*.
That state lives in a profile:

    {"base_url": "https://gw.example.com", "access_token": "...", "user_id": 1}

Profiles are stored in a JSON config file (default
``~/.config/cli-anything-newapi/profiles.json``). One profile is "active" and
is used when no explicit connection is given on the command line.

Resolution precedence for a single command:
    1. explicit CLI flags (``--base-url`` + ``--token`` + ``--user-id``)
    2. ``--profile NAME`` (or the active profile)
    3. environment variables ``NEW_API_BASE_URL`` / ``NEW_API_ACCESS_TOKEN`` /
       ``NEW_API_USER_ID``
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from cli_anything.newapi.utils.newapi_backend import NewApiClient


# ── config paths ──────────────────────────────────────────────────────────

def _default_config_dir() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "cli-anything-newapi"


def default_config_path() -> Path:
    override = os.environ.get("NEW_API_CONFIG")
    if override:
        return Path(override).expanduser()
    return _default_config_dir() / "profiles.json"


# ── locked JSON save (guides/session-locking.md) ──────────────────────────

def _locked_save_json(path: str | Path, data: Any, **dump_kwargs: Any) -> None:
    """Atomically write JSON with exclusive file locking.

    Opens ``r+`` (no truncation on open), acquires the lock, then truncates
    *inside* the lock so concurrent writers cannot corrupt the file.
    """
    path = os.fspath(path)
    try:
        f = open(path, "r+")
    except FileNotFoundError:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        f = open(path, "w")
    with f:
        locked = False
        try:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            locked = True
        except (ImportError, OSError):
            pass  # Windows / unsupported FS — proceed unlocked
        try:
            f.seek(0)
            f.truncate()
            json.dump(data, f, **dump_kwargs)
            f.flush()
            os.fsync(f.fileno())
        finally:
            if locked:
                import fcntl

                fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def load_json(path: str | Path) -> Any:
    p = Path(path)
    if not p.is_file():
        return None
    try:
        with p.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None


# ── config model ──────────────────────────────────────────────────────────

@dataclass
class Profile:
    name: str
    base_url: str
    access_token: str
    user_id: int | str
    username: str = ""

    def to_dict(self) -> dict:
        return {
            "base_url": self.base_url,
            "access_token": self.access_token,
            "user_id": self.user_id,
            "username": self.username,
        }

    @classmethod
    def from_dict(cls, name: str, d: dict) -> "Profile":
        return cls(
            name=name,
            base_url=d.get("base_url", ""),
            access_token=d.get("access_token", ""),
            user_id=d.get("user_id", ""),
            username=d.get("username", ""),
        )


@dataclass
class Config:
    """In-memory representation of the profiles config file."""

    active: str = ""
    profiles: dict[str, Profile] = field(default_factory=dict)
    path: str = ""

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        path = Path(path) if path else default_config_path()
        raw = load_json(path) or {}
        profiles = {
            name: Profile.from_dict(name, d)
            for name, d in (raw.get("profiles") or {}).items()
            if isinstance(d, dict)
        }
        return cls(active=raw.get("active", ""), profiles=profiles, path=str(path))

    def save(self) -> None:
        data = {
            "active": self.active,
            "profiles": {n: p.to_dict() for n, p in self.profiles.items()},
        }
        _locked_save_json(self.path, data, indent=2, ensure_ascii=False)

    # ── profile operations ───────────────────────────────────────────────

    def list_profiles(self) -> list[Profile]:
        return [self.profiles[n] for n in self.profiles]

    def get(self, name: str) -> Profile | None:
        return self.profiles.get(name)

    def active_profile(self) -> Profile | None:
        return self.profiles.get(self.active) if self.active else None

    def upsert(self, profile: Profile, make_active: bool = True) -> None:
        self.profiles[profile.name] = profile
        if make_active:
            self.active = profile.name

    def remove(self, name: str) -> bool:
        if name not in self.profiles:
            return False
        del self.profiles[name]
        if self.active == name:
            self.active = next(iter(self.profiles), "")
        return True

    def set_active(self, name: str) -> None:
        if name not in self.profiles:
            raise KeyError(f"no such profile: {name}")
        self.active = name


# ── connection resolution ─────────────────────────────────────────────────

@dataclass
class Connection:
    base_url: str
    access_token: str
    user_id: int | str
    source: str = ""  # how it was resolved, for diagnostics

    def make_client(
        self, *, timeout: float = 30.0, transport: httpx.BaseTransport | None = None
    ) -> NewApiClient:
        return NewApiClient(
            base_url=self.base_url,
            access_token=self.access_token,
            user_id=self.user_id,
            timeout=timeout,
            transport=transport,
        )


class ConnectionError_(Exception):
    """Raised when a usable connection cannot be resolved."""


def _env(name: str) -> str:
    val = os.environ.get(name)
    return val.strip() if val else ""


def resolve_connection(
    *,
    base_url: str | None = None,
    access_token: str | None = None,
    user_id: int | str | None = None,
    profile: str | None = None,
    config_path: str | Path | None = None,
) -> Connection:
    """Resolve a usable connection following the documented precedence."""
    base_url = (base_url or "").strip()
    access_token = (access_token or "").strip()
    user_id = ("" if user_id in (None, "") else str(user_id)).strip()

    # 1. explicit flags — only honored when a complete triple is given
    if base_url and access_token and user_id:
        return Connection(base_url, access_token, user_id, source="flags")

    # 2. named / active profile
    cfg = Config.load(config_path)
    chosen = cfg.get(profile) if profile else cfg.active_profile()
    if chosen is not None:
        # let explicit flags override individual fields of the profile
        b = base_url or chosen.base_url
        t = access_token or chosen.access_token
        u = user_id or str(chosen.user_id)
        if b and t and u:
            src = f"profile:{chosen.name}"
            return Connection(b, t, u, source=src)

    # 3. environment
    eb, et, eu = _env("NEW_API_BASE_URL"), _env("NEW_API_ACCESS_TOKEN"), _env("NEW_API_USER_ID")
    if eb and et and eu:
        return Connection(eb, et, eu, source="env")

    raise ConnectionError_(
        "No new-api connection configured. Set one with:\n"
        "  cli-anything-newapi connect            # interactive\n"
        "  cli-anything-newapi profile add ...    # non-interactive\n"
        "or export NEW_API_BASE_URL / NEW_API_ACCESS_TOKEN / NEW_API_USER_ID."
    )


# ── helpers ───────────────────────────────────────────────────────────────

def mask_token(token: str, visible: int = 4) -> str:
    if not token:
        return ""
    if len(token) <= visible:
        return "*" * len(token)
    return token[:visible] + "…" + "*" * (len(token) - visible - 1)
