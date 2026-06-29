"""cli-anything-newapi — Click CLI + REPL for the new-api backend.

Global options live on the root group and precede the subcommand, matching the
cli-anything convention::

    cli-anything-newapi --json channel list
    cli-anything-newapi --dry-run channel create --name t --type 1 --key sk-x …

With no subcommand, the REPL starts. Connection (base URL + access token +
user id) is resolved per call from flags → profile → env (see connection.py).
"""

from __future__ import annotations

import json
import os
import shlex
from dataclasses import dataclass
from typing import Any

import click

from cli_anything.newapi import __version__
from cli_anything.newapi.core import (
    account,
    channel as channel_mod,
    group as group_mod,
    log as log_mod,
    model as model_mod,
    option as option_mod,
    redemption as redemption_mod,
    session as session_mod,
    token as token_mod,
    user as user_mod,
)
from cli_anything.newapi.core.connection import (
    Config,
    ConnectionError_,
    Profile,
    mask_token,
    resolve_connection,
)
from cli_anything.newapi.utils.newapi_backend import NewApiClient, NewApiError
from cli_anything.newapi.utils.output import (
    emit_json,
    render_list,
    render_message,
    render_raw,
    render_single,
)
from cli_anything.newapi.utils.repl_skin import ReplSkin


# ── per-call state ────────────────────────────────────────────────────────

@dataclass
class State:
    json_mode: bool = False
    dry_run: bool = False
    profile: str | None = None
    base_url: str | None = None
    token: str | None = None
    user_id: str | None = None
    timeout: float = 30.0
    config_path: str | None = None
    verbose: bool = False
    skin: ReplSkin = None  # type: ignore[assignment]

    def client(self, *, transport=None) -> NewApiClient:
        try:
            conn = resolve_connection(
                base_url=self.base_url,
                access_token=self.token,
                user_id=self.user_id,
                profile=self.profile,
                config_path=self.config_path,
            )
        except ConnectionError_:
            # --dry-run never sends, so placeholder creds are fine as long as
            # we know where the request *would* go.
            if not self.dry_run:
                raise
            base = self.base_url
            if not base:
                cfg = Config.load(self.config_path)
                p = cfg.active_profile()
                base = p.base_url if p and p.base_url else os.environ.get("NEW_API_BASE_URL", "")
            return NewApiClient(base or "http://<unset>", "<dry-run>", 1,
                                 timeout=self.timeout, transport=transport)
        return conn.make_client(timeout=self.timeout, transport=transport)


_IN_REPL = False


def _fail(state: State, exc: Exception) -> "Any":
    if state.json_mode:
        emit_json({"success": False, "message": str(exc)})
    else:
        state.skin.error(str(exc))
    raise SystemExit(1)


def _base_url_only(state: State) -> str:
    """Resolve just a base URL (for public endpoints, before any profile)."""
    if state.base_url:
        return state.base_url
    cfg = Config.load(state.config_path)
    p = cfg.active_profile()
    if p and p.base_url:
        return p.base_url
    env = os.environ.get("NEW_API_BASE_URL")
    if env:
        return env.strip()
    raise ConnectionError_(
        "Need --base-url or an active profile (try `cli-anything-newapi connect`)."
    )


# ── display columns ───────────────────────────────────────────────────────

CHANNEL_COLS = [
    ("id", "ID"), ("name", "Name"), ("type", "Type"), ("status", "Status"),
    ("group", "Group"), ("models", "Models"), ("balance", "Bal"),
    ("response_time", "ms"), ("priority", "Pri"),
]
USER_COLS = [
    ("id", "ID"), ("username", "Username"), ("display_name", "Name"),
    ("role", "Role"), ("status", "Status"), ("group", "Group"),
    ("quota", "Quota"), ("used_quota", "Used"),
]
TOKEN_COLS = [
    ("id", "ID"), ("name", "Name"), ("key", "Key"), ("status", "Status"),
    ("remain_quota", "Remain"), ("used_quota", "Used"), ("unlimited_quota", "Unlim"),
]
LOG_COLS = [
    ("id", "ID"), ("created_at", "Created"), ("type", "Type"),
    ("username", "User"), ("model_name", "Model"), ("quota", "Quota"),
    ("channel_name", "Channel"), ("use_time", "ms"),
]
MODEL_COLS = [("id", "ID"), ("model_name", "Model"), ("vendor_id", "Vendor"), ("status", "Status")]
REDEMPTION_COLS = [("id", "ID"), ("name", "Name"), ("key", "Key"), ("status", "Status"), ("quota", "Quota")]
PROFILE_COLS_TEMPLATE = ["name", "base_url", "user_id", "username", "token", "active"]

ROLE_NAMES = {0: "guest", 1: "common", 10: "admin", 100: "root"}
STATUS_NAMES = {1: "enabled", 2: "disabled", 3: "deleted"}


# ── root group ────────────────────────────────────────────────────────────

@click.group(invoke_without_command=True, context_settings={"help_option_names": ["-h", "--help"]})
@click.option("--json", "json_mode", is_flag=True, help="Output raw JSON (for agents).")
@click.option("--dry-run", is_flag=True, help="Writes print the request and send nothing; "
              "profile mutations are not saved.")
@click.option("--profile", "-P", default=None, help="Connection profile to use.")
@click.option("--base-url", default=None, help="new-api base URL (overrides profile).")
@click.option("--token", default=None, help="System access token (overrides profile).")
@click.option("--user-id", default=None, help="Numeric user id (overrides profile).")
@click.option("--timeout", type=float, default=30.0, help="HTTP timeout (seconds).")
@click.option("--config", "config_path", default=None, help="Profiles config file path.")
@click.option("--verbose", is_flag=True, help="Verbose diagnostics.")
@click.version_option(__version__, prog_name="cli-anything-newapi")
@click.pass_context
def cli(ctx, json_mode, dry_run, profile, base_url, token, user_id, timeout, config_path, verbose):
    """Operate the new-api backend from the command line."""
    ctx.obj = State(
        json_mode=json_mode, dry_run=dry_run, profile=profile, base_url=base_url,
        token=token, user_id=user_id, timeout=timeout, config_path=config_path,
        verbose=verbose, skin=ReplSkin("newapi", version=__version__),
    )
    if ctx.invoked_subcommand is None and not _IN_REPL:
        _start_repl(ctx.obj)


# ── REPL ──────────────────────────────────────────────────────────────────

_REPL_COMMANDS = {
    "channel <list|get|create|update|test|balance|copy|delete|…>": "manage provider channels",
    "user <list|get|create|manage|delete|…>": "manage users",
    "token <list|create|key|delete|…>": "manage API keys",
    "log <list|stat|self>": "query logs / usage",
    "model <list|create|missing|…>": "model registry",
    "option <list|get|set>": "system settings (root)",
    "redemption <create|list|…>": "redemption codes",
    "group list": "user groups",
    "status": "server / whoami / setup",
    "profile <list|use|remove|test>": "connection profiles",
    "history": "command history",
    "help": "show this help",
    "quit": "exit",
}


def _start_repl(state: State) -> None:
    global _IN_REPL
    _IN_REPL = True
    skin = state.skin
    skin.print_banner()
    pt = skin.create_prompt_session()
    try:
        while True:
            try:
                line = skin.get_input(pt, context="new-api")
            except (EOFError, KeyboardInterrupt):
                break
            line = (line or "").strip()
            if not line:
                continue
            if line.lower() in ("quit", "exit", "q"):
                break
            if line.lower() in ("help", "?"):
                skin.help(_REPL_COMMANDS)
                continue
            _repl_dispatch(state, line)
    finally:
        _IN_REPL = False
        skin.print_goodbye()


def _repl_dispatch(state: State, line: str) -> None:
    try:
        args = shlex.split(line)
    except ValueError as e:
        state.skin.error(f"parse error: {e}")
        return
    try:
        cli.main(args, prog_name="cli-anything-newapi", standalone_mode=False)
    except (NewApiError, ConnectionError_) as e:
        state.skin.error(str(e))
    except click.exceptions.UsageError as e:
        e.show()
    except (click.exceptions.Abort, SystemExit):
        pass
    except click.ClickException as e:
        e.show()


# ── connect / profile ─────────────────────────────────────────────────────

@cli.command()
@click.option("--base-url", default=None, help="new-api base URL.")
@click.option("--name", default=None, help="Profile name to save as (default: 'default').")
@click.pass_context
def connect(ctx, base_url, name):
    """Configure a connection profile (interactive)."""
    state: State = ctx.obj
    skin = state.skin
    try:
        base_url = base_url or click.prompt("new-api base URL")
        method = click.prompt(
            "Authenticate via", type=click.Choice(["password", "token"]), default="password"
        )
        username = ""
        if method == "password":
            username = click.prompt("username")
            password = click.prompt("password", hide_input=True, confirmation_prompt=False)
            result = account.bootstrap_root(base_url, username, password)
            token, uid = result.access_token, result.user_id
            if result.created_root:
                skin.warning("Root user did not exist — created it with your credentials.")
        else:
            token = click.prompt("access token", hide_input=True)
            uid = click.prompt("user id", type=int)

        with NewApiClient(base_url, token, uid, timeout=state.timeout) as c:
            who = user_mod.get_self(c)
        uname = (who.get("data") or {}).get("username", username)

        name = name or click.prompt("save as profile", default="default")
        cfg = Config.load(state.config_path)
        cfg.upsert(Profile(name, base_url, token, uid, username=uname), make_active=True)
        if state.dry_run:
            skin.warning("--dry-run: profile NOT saved.")
        else:
            cfg.save()
        if state.json_mode:
            emit_json({"success": True, "profile": name, "base_url": base_url,
                       "user_id": uid, "username": uname, "token": mask_token(token)})
        else:
            skin.success(f"Connected as {uname} (id={uid}) → profile '{name}'")
            skin.status("base url", base_url)
            skin.status("token", mask_token(token))
    except (NewApiError, ConnectionError_, Exception) as e:
        _fail(state, e)


@cli.group(name="profile")
def profile_grp():
    """Manage connection profiles."""


@profile_grp.command("list")
@click.pass_context
def profile_list(ctx):
    state: State = ctx.obj
    cfg = Config.load(state.config_path)
    rows = []
    for p in cfg.list_profiles():
        rows.append([p.name, p.base_url, p.user_id, p.username or "-", mask_token(p.access_token),
                     "*" if p.name == cfg.active else ""])
    if state.json_mode:
        emit_json({"active": cfg.active,
                   "profiles": {p.name: {**p.to_dict(), "access_token": mask_token(p.access_token)}
                                for p in cfg.list_profiles()}})
        return
    if not rows:
        state.skin.info("No profiles. Run `cli-anything-newapi connect`.")
        return
    state.skin.table(["Name", "Base URL", "UID", "Username", "Token", "Active"], rows)


@profile_grp.command("add")
@click.option("--name", required=True)
@click.option("--base-url", required=True)
@click.option("--token", "access_token", required=True)
@click.option("--user-id", "user_id", type=int, required=True)
@click.option("--username", default="")
@click.option("--active/--no-active", default=True)
@click.pass_context
def profile_add(ctx, name, base_url, access_token, user_id, username, active):
    state: State = ctx.obj
    cfg = Config.load(state.config_path)
    cfg.upsert(Profile(name, base_url, access_token, user_id, username=username), make_active=active)
    if state.dry_run:
        state.skin.warning("--dry-run: profile NOT saved.")
    else:
        cfg.save()
    render_message({"success": True, "message": f"profile '{name}' saved"},
                   json_mode=state.json_mode, skin=state.skin)


@profile_grp.command("use")
@click.argument("name")
@click.pass_context
def profile_use(ctx, name):
    state: State = ctx.obj
    cfg = Config.load(state.config_path)
    try:
        cfg.set_active(name)
    except KeyError as e:
        _fail(state, e)
    if state.dry_run:
        state.skin.warning("--dry-run: not saved.")
    else:
        cfg.save()
    render_message({"success": True, "message": f"active profile: {name}"},
                   json_mode=state.json_mode, skin=state.skin)


@profile_grp.command("remove")
@click.argument("name")
@click.pass_context
def profile_remove(ctx, name):
    state: State = ctx.obj
    cfg = Config.load(state.config_path)
    if not cfg.remove(name):
        _fail(state, KeyError(f"no such profile: {name}"))
    if state.dry_run:
        state.skin.warning("--dry-run: not saved.")
    else:
        cfg.save()
    render_message({"success": True, "message": f"removed profile '{name}'"},
                   json_mode=state.json_mode, skin=state.skin)


@profile_grp.command("test")
@click.argument("name", required=False)
@click.pass_context
def profile_test(ctx, name):
    state: State = ctx.obj
    cfg = Config.load(state.config_path)
    p = cfg.get(name) if name else cfg.active_profile()
    if p is None:
        _fail(state, KeyError("no such profile" + (f": {name}" if name else " (no active profile)")))
    try:
        with NewApiClient(p.base_url, p.access_token, p.user_id, timeout=state.timeout) as c:
            who = user_mod.get_self(c)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_single(who, json_mode=state.json_mode, skin=state.skin,
                  fields=[("username", "Username"), ("role", "Role"), ("group", "Group"),
                          ("quota", "Quota")], title=f"Profile '{p.name}'")


# ── status ────────────────────────────────────────────────────────────────

@cli.group(name="status", invoke_without_command=True)
@click.pass_context
def status_grp(ctx):
    """Server / account status."""
    if ctx.invoked_subcommand is None:
        ctx.invoke(status_server)


@status_grp.command("server")
@click.pass_context
def status_server(ctx):
    state: State = ctx.obj
    try:
        base = _base_url_only(state)
        data = account.server_status(base, timeout=state.timeout)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_single({"success": True, "data": data}, json_mode=state.json_mode, skin=state.skin,
                  fields=[("version", "Version"), ("server_address", "Server address"),
                          ("start_time", "Start time")], title="Server")


@status_grp.command("setup")
@click.pass_context
def status_setup(ctx):
    state: State = ctx.obj
    try:
        base = _base_url_only(state)
        data = account.instance_status(base, timeout=state.timeout)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_single({"success": True, "data": data}, json_mode=state.json_mode, skin=state.skin,
                  fields=[("status", "Setup done"), ("root_init", "Root initialized"),
                          ("database_type", "Database")], title="Setup")


@status_grp.command("whoami")
@click.pass_context
def status_whoami(ctx):
    state: State = ctx.obj
    try:
        with state.client() as c:
            env = user_mod.get_self(c)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_single(env, json_mode=state.json_mode, skin=state.skin,
                  fields=[("username", "Username"), ("id", "ID"), ("role", "Role"),
                          ("group", "Group"), ("quota", "Quota"), ("used_quota", "Used")],
                  title="Current user")


# ── raw escape hatch (shared) ─────────────────────────────────────────────

def _raw(ctx, method, path, params, body_file):
    state: State = ctx.obj
    params_dict = {}
    for kv in params or []:
        if "=" in kv:
            k, v = kv.split("=", 1)
            params_dict[k] = v
    body = None
    if body_file:
        with open(body_file, "r", encoding="utf-8") as f:
            body = json.load(f)
    try:
        with state.client() as c:
            env = c.request(method.upper(), path, params=params_dict or None, json_body=body)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_raw(env, json_mode=state.json_mode, skin=state.skin)


def _raw_options(fn):
    fn = click.argument("method")(fn)
    fn = click.argument("path")(fn)
    fn = click.option("--params", "-p", multiple=True, help="query param k=v (repeatable)")(fn)
    fn = click.option("--body", "body_file", type=click.Path(exists=True),
                      help="JSON file for request body")(fn)
    fn = click.pass_context(fn)
    return fn


# ── channel ───────────────────────────────────────────────────────────────

@cli.group()
def channel():
    """Manage provider channels."""


@channel.command("list")
@click.option("--page", "-p", type=int, default=1)
@click.option("--page-size", "-s", type=int, default=10)
@click.option("--status", default=None)
@click.option("--type", "type_", type=int, default=None)
@click.option("--group", default=None)
@click.option("--tag", default=None)
@click.pass_context
def channel_list(ctx, page, page_size, status, type_, group, tag):
    state = ctx.obj
    try:
        with state.client() as c:
            env = channel_mod.list_channels(c, page=page, page_size=page_size, status=status,
                                            type=type_, group=group, tag=tag)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_list(env, json_mode=state.json_mode, skin=state.skin, columns=CHANNEL_COLS, title="Channels")


@channel.command("get")
@click.argument("channel_id", type=int)
@click.pass_context
def channel_get(ctx, channel_id):
    state = ctx.obj
    try:
        with state.client() as c:
            env = channel_mod.get_channel(c, channel_id)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_single(env, json_mode=state.json_mode, skin=state.skin,
                  fields=[("id", "ID"), ("name", "Name"), ("type", "Type"), ("status", "Status"),
                          ("base_url", "Base URL"), ("models", "Models"), ("group", "Group"),
                          ("balance", "Balance"), ("response_time", "Latency (ms)"),
                          ("priority", "Priority")], title=f"Channel {channel_id}")


@channel.command("search")
@click.argument("keyword")
@click.pass_context
def channel_search(ctx, keyword):
    state = ctx.obj
    try:
        with state.client() as c:
            env = channel_mod.search_channels(c, keyword)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_list(env, json_mode=state.json_mode, skin=state.skin, columns=CHANNEL_COLS, title="Channels")


@channel.command("create")
@click.option("--name", required=True)
@click.option("--type", "type_", type=int, required=True, help="Channel type id (1=OpenAI, …).")
@click.option("--key", "key_", required=True, help="Upstream API key.")
@click.option("--base-url", default=None)
@click.option("--models", default=None, help="Comma-separated model list.")
@click.option("--group", default=None)
@click.option("--tag", default=None)
@click.option("--test-model", default=None)
@click.option("--model-mapping", default=None)
@click.option("--priority", type=int, default=None)
@click.option("--weight", type=int, default=None)
@click.option("--mode", type=click.Choice(["single", "batch", "multi_to_single"]), default="single")
@click.option("--from-json", "from_json", type=click.Path(exists=True),
              help="Full channel object JSON (overrides individual flags).")
@click.pass_context
def channel_create(ctx, name, type_, key_, base_url, models, group, tag, test_model,
                   model_mapping, priority, weight, mode, from_json):
    state = ctx.obj
    if from_json:
        with open(from_json, "r", encoding="utf-8") as f:
            ch = json.load(f)
    else:
        ch = {"name": name, "type": type_, "key": key_}
        for k, v in (("base_url", base_url), ("models", models), ("group", group), ("tag", tag),
                     ("test_model", test_model), ("model_mapping", model_mapping),
                     ("priority", priority), ("weight", weight)):
            if v is not None:
                ch[k] = v
    try:
        with state.client() as c:
            env = channel_mod.create_channel(c, ch, mode=mode, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    if state.json_mode or state.dry_run:
        render_raw(env, json_mode=state.json_mode, skin=state.skin)
    else:
        state.skin.success(env.get("message") or "Channel created")


@channel.command("update")
@click.option("--id", "channel_id", type=int, required=True)
@click.option("--name", default=None)
@click.option("--base-url", default=None)
@click.option("--models", default=None)
@click.option("--group", default=None)
@click.option("--tag", default=None)
@click.option("--priority", type=int, default=None)
@click.option("--weight", type=int, default=None)
@click.option("--from-json", "from_json", type=click.Path(exists=True))
@click.pass_context
def channel_update(ctx, channel_id, name, base_url, models, group, tag, priority, weight, from_json):
    state = ctx.obj
    if from_json:
        with open(from_json, "r", encoding="utf-8") as f:
            ch = json.load(f)
    else:
        ch = {"id": channel_id}
        for k, v in (("name", name), ("base_url", base_url), ("models", models), ("group", group),
                     ("tag", tag), ("priority", priority), ("weight", weight)):
            if v is not None:
                ch[k] = v
    ch["id"] = channel_id
    try:
        with state.client() as c:
            env = channel_mod.update_channel(c, ch, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_raw(env, json_mode=state.json_mode, skin=state.skin)


@channel.command("status")
@click.argument("channel_id", type=int)
@click.argument("status", type=int)
@click.pass_context
def channel_status(ctx, channel_id, status):
    state = ctx.obj
    try:
        with state.client() as c:
            env = channel_mod.set_channel_status(c, channel_id, status, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_raw(env, json_mode=state.json_mode, skin=state.skin)


@channel.command("test")
@click.argument("channel_id", type=int)
@click.option("--model", default=None)
@click.pass_context
def channel_test(ctx, channel_id, model):
    state = ctx.obj
    try:
        with state.client() as c:
            env = channel_mod.test_channel(c, channel_id, model=model)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    # `time`/`error_code` are top-level in this envelope.
    if state.json_mode:
        emit_json(env)
    else:
        if env.get("success"):
            state.skin.success(f"OK — {env.get('time')}s")
        else:
            state.skin.error(f"{env.get('message')} (code {env.get('error_code')})")


@channel.command("balance")
@click.argument("channel_id", type=int)
@click.pass_context
def channel_balance(ctx, channel_id):
    state = ctx.obj
    try:
        with state.client() as c:
            env = channel_mod.update_channel_balance(c, channel_id)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    if state.json_mode:
        emit_json(env)
    else:
        state.skin.status("Balance (USD)", str(env.get("balance")))


@channel.command("copy")
@click.argument("channel_id", type=int)
@click.option("--suffix", default=None)
@click.option("--reset-balance/--keep-balance", default=True)
@click.pass_context
def channel_copy(ctx, channel_id, suffix, reset_balance):
    state = ctx.obj
    try:
        with state.client() as c:
            env = channel_mod.copy_channel(c, channel_id, suffix=suffix,
                                           reset_balance=reset_balance, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_raw(env, json_mode=state.json_mode, skin=state.skin)


@channel.command("models")
@click.argument("channel_id", type=int)
@click.pass_context
def channel_models(ctx, channel_id):
    state = ctx.obj
    try:
        with state.client() as c:
            env = channel_mod.fetch_upstream_models(c, channel_id)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_raw(env, json_mode=state.json_mode, skin=state.skin)


@channel.command("delete")
@click.argument("channel_id", type=int)
@click.pass_context
def channel_delete(ctx, channel_id):
    state = ctx.obj
    try:
        with state.client() as c:
            env = channel_mod.delete_channel(c, channel_id, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_message(env, json_mode=state.json_mode, skin=state.skin, ok="Channel deleted")


@channel.command("delete-batch")
@click.option("--ids", required=True, help="Comma-separated channel ids.")
@click.pass_context
def channel_delete_batch(ctx, ids):
    state = ctx.obj
    id_list = [int(x) for x in ids.split(",") if x.strip()]
    try:
        with state.client() as c:
            env = channel_mod.delete_channels_batch(c, id_list, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_message(env, json_mode=state.json_mode, skin=state.skin)


@channel.command("raw")
@_raw_options
def channel_raw(ctx, method, path, params, body_file):
    """Escape hatch: arbitrary /api/channel/* call."""
    _raw(ctx, method, path, params, body_file)


# ── user ──────────────────────────────────────────────────────────────────

@cli.group()
def user():
    """Manage users."""


@user.command("list")
@click.option("--page", "-p", type=int, default=1)
@click.option("--page-size", "-s", type=int, default=10)
@click.pass_context
def user_list(ctx, page, page_size):
    state = ctx.obj
    try:
        with state.client() as c:
            env = user_mod.list_users(c, page=page, page_size=page_size)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    _augment_user_rows(env)
    render_list(env, json_mode=state.json_mode, skin=state.skin, columns=USER_COLS, title="Users")


def _augment_user_rows(env: dict) -> None:
    """Replace role/status ints with readable names in table data only."""
    data = env.get("data") if isinstance(env, dict) else None
    if not isinstance(data, dict):
        return
    for it in data.get("items") or []:
        if isinstance(it, dict):
            it["role"] = ROLE_NAMES.get(it.get("role"), it.get("role"))
            it["status"] = STATUS_NAMES.get(it.get("status"), it.get("status"))


@user.command("get")
@click.argument("user_id", type=int)
@click.pass_context
def user_get(ctx, user_id):
    state = ctx.obj
    try:
        with state.client() as c:
            env = user_mod.get_user(c, user_id)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_single(env, json_mode=state.json_mode, skin=state.skin,
                  fields=[("id", "ID"), ("username", "Username"), ("display_name", "Name"),
                          ("role", "Role"), ("status", "Status"), ("group", "Group"),
                          ("quota", "Quota"), ("used_quota", "Used"), ("email", "Email")],
                  title=f"User {user_id}")


@user.command("search")
@click.argument("keyword")
@click.pass_context
def user_search(ctx, keyword):
    state = ctx.obj
    try:
        with state.client() as c:
            env = user_mod.search_users(c, keyword)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    _augment_user_rows(env)
    render_list(env, json_mode=state.json_mode, skin=state.skin, columns=USER_COLS, title="Users")


@user.command("create")
@click.option("--username", required=True)
@click.option("--password", required=True)
@click.option("--display-name", default=None)
@click.option("--role", type=int, default=None, help="1=common, 10=admin (must be < yours).")
@click.option("--from-json", "from_json", type=click.Path(exists=True))
@click.pass_context
def user_create(ctx, username, password, display_name, role, from_json):
    state = ctx.obj
    if from_json:
        with open(from_json, "r", encoding="utf-8") as f:
            u = json.load(f)
    else:
        u = {"username": username, "password": password}
        if display_name is not None:
            u["display_name"] = display_name
        if role is not None:
            u["role"] = role
    try:
        with state.client() as c:
            env = user_mod.create_user(c, u, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    if state.json_mode or state.dry_run:
        render_raw(env, json_mode=state.json_mode, skin=state.skin)
    else:
        state.skin.success(env.get("message") or "User created")


@user.command("update")
@click.option("--id", "user_id", type=int, required=True)
@click.option("--password", default=None)
@click.option("--display-name", default=None)
@click.option("--group", default=None)
@click.option("--quota", type=int, default=None)
@click.option("--from-json", "from_json", type=click.Path(exists=True))
@click.pass_context
def user_update(ctx, user_id, password, display_name, group, quota, from_json):
    state = ctx.obj
    if from_json:
        with open(from_json, "r", encoding="utf-8") as f:
            u = json.load(f)
    else:
        u = {"id": user_id}
        for k, v in (("password", password), ("display_name", display_name),
                     ("group", group), ("quota", quota)):
            if v is not None:
                u[k] = v
    u["id"] = user_id
    try:
        with state.client() as c:
            env = user_mod.update_user(c, u, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_message(env, json_mode=state.json_mode, skin=state.skin, ok="User updated")


@user.command("manage")
@click.argument("user_id", type=int)
@click.option("--action", required=True,
              type=click.Choice(["disable", "enable", "delete", "promote", "demote", "add_quota"]))
@click.option("--value", type=int, default=None)
@click.option("--mode", type=click.Choice(["add", "subtract", "override"]), default=None)
@click.pass_context
def user_manage(ctx, user_id, action, value, mode):
    state = ctx.obj
    try:
        with state.client() as c:
            env = user_mod.manage_user(c, user_id, action, value=value, mode=mode, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_raw(env, json_mode=state.json_mode, skin=state.skin)


@user.command("delete")
@click.argument("user_id", type=int)
@click.pass_context
def user_delete(ctx, user_id):
    state = ctx.obj
    try:
        with state.client() as c:
            env = user_mod.delete_user(c, user_id, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_message(env, json_mode=state.json_mode, skin=state.skin, ok="User deleted")


@user.command("raw")
@_raw_options
def user_raw(ctx, method, path, params, body_file):
    _raw(ctx, method, path, params, body_file)


# ── token ─────────────────────────────────────────────────────────────────

@cli.group()
def token():
    """Manage API tokens (sk- keys)."""


def _augment_token_rows(env: dict) -> None:
    data = env.get("data") if isinstance(env, dict) else None
    if not isinstance(data, dict):
        return
    for it in data.get("items") or []:
        if isinstance(it, dict):
            it["status"] = STATUS_NAMES.get(it.get("status"), it.get("status"))


@token.command("list")
@click.option("--page", "-p", type=int, default=1)
@click.option("--page-size", "-s", type=int, default=10)
@click.pass_context
def token_list(ctx, page, page_size):
    state = ctx.obj
    try:
        with state.client() as c:
            env = token_mod.list_tokens(c, page=page, page_size=page_size)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    _augment_token_rows(env)
    render_list(env, json_mode=state.json_mode, skin=state.skin, columns=TOKEN_COLS, title="Tokens")


@token.command("get")
@click.argument("token_id", type=int)
@click.pass_context
def token_get(ctx, token_id):
    state = ctx.obj
    try:
        with state.client() as c:
            env = token_mod.get_token(c, token_id)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_single(env, json_mode=state.json_mode, skin=state.skin,
                  fields=[("id", "ID"), ("name", "Name"), ("key", "Key"), ("status", "Status"),
                          ("remain_quota", "Remain"), ("expired_time", "Expires"),
                          ("model_limits", "Model limits")], title=f"Token {token_id}")


@token.command("search")
@click.argument("keyword")
@click.pass_context
def token_search(ctx, keyword):
    state = ctx.obj
    try:
        with state.client() as c:
            env = token_mod.search_tokens(c, keyword)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    _augment_token_rows(env)
    render_list(env, json_mode=state.json_mode, skin=state.skin, columns=TOKEN_COLS, title="Tokens")


@token.command("create")
@click.option("--name", required=True)
@click.option("--remain-quota", type=int, default=None)
@click.option("--expired-time", type=int, default=None, help="Unix ts; -1 = never.")
@click.option("--unlimited-quota", is_flag=True, default=False)
@click.option("--model-limits", default=None)
@click.option("--allow-ips", default=None)
@click.option("--group", default=None)
@click.option("--cross-group-retry", is_flag=True, default=False)
@click.option("--from-json", "from_json", type=click.Path(exists=True))
@click.pass_context
def token_create(ctx, name, remain_quota, expired_time, unlimited_quota, model_limits,
                 allow_ips, group, cross_group_retry, from_json):
    state = ctx.obj
    if from_json:
        with open(from_json, "r", encoding="utf-8") as f:
            t = json.load(f)
    else:
        t = {"name": name}
        if remain_quota is not None:
            t["remain_quota"] = remain_quota
        if expired_time is not None:
            t["expired_time"] = expired_time
        if unlimited_quota:
            t["unlimited_quota"] = True
        if model_limits is not None:
            t["model_limits"] = model_limits
        if allow_ips is not None:
            t["allow_ips"] = allow_ips
        if group is not None:
            t["group"] = group
        if cross_group_retry:
            t["cross_group_retry"] = True
    try:
        with state.client() as c:
            env = token_mod.create_token(c, t, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    if state.json_mode or state.dry_run:
        render_raw(env, json_mode=state.json_mode, skin=state.skin)
    else:
        state.skin.success(env.get("message") or "Token created")


@token.command("update")
@click.option("--id", "token_id", type=int, required=True)
@click.option("--name", default=None)
@click.option("--remain-quota", type=int, default=None)
@click.option("--expired-time", type=int, default=None)
@click.option("--from-json", "from_json", type=click.Path(exists=True))
@click.pass_context
def token_update(ctx, token_id, name, remain_quota, expired_time, from_json):
    state = ctx.obj
    if from_json:
        with open(from_json, "r", encoding="utf-8") as f:
            t = json.load(f)
    else:
        t = {"id": token_id}
        if name is not None:
            t["name"] = name
        if remain_quota is not None:
            t["remain_quota"] = remain_quota
        if expired_time is not None:
            t["expired_time"] = expired_time
    t["id"] = token_id
    try:
        with state.client() as c:
            env = token_mod.update_token(c, t, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_raw(env, json_mode=state.json_mode, skin=state.skin)


@token.command("delete")
@click.argument("token_id", type=int)
@click.pass_context
def token_delete(ctx, token_id):
    state = ctx.obj
    try:
        with state.client() as c:
            env = token_mod.delete_token(c, token_id, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_message(env, json_mode=state.json_mode, skin=state.skin, ok="Token deleted")


@token.command("delete-batch")
@click.option("--ids", required=True, help="Comma-separated token ids.")
@click.pass_context
def token_delete_batch(ctx, ids):
    state = ctx.obj
    id_list = [int(x) for x in ids.split(",") if x.strip()]
    try:
        with state.client() as c:
            env = token_mod.delete_tokens_batch(c, id_list, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_message(env, json_mode=state.json_mode, skin=state.skin)


@token.command("key")
@click.argument("token_id", type=int)
@click.pass_context
def token_key(ctx, token_id):
    """Fetch the full sk- key (sensitive)."""
    state = ctx.obj
    try:
        with state.client() as c:
            env = token_mod.get_token_key(c, token_id)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_raw(env, json_mode=state.json_mode, skin=state.skin)


@token.command("raw")
@_raw_options
def token_raw(ctx, method, path, params, body_file):
    _raw(ctx, method, path, params, body_file)


# ── log ───────────────────────────────────────────────────────────────────

@cli.group()
def log():
    """Query request logs & usage."""


def _log_filter_opts(fn):
    for opt in (
        click.option("--type", "type", type=int, default=None),
        click.option("--start", "start_timestamp", type=int, default=None, help="Unix ts"),
        click.option("--end", "end_timestamp", type=int, default=None, help="Unix ts"),
        click.option("--username", default=None),
        click.option("--token-name", default=None),
        click.option("--model", "model_name", default=None),
        click.option("--channel", type=int, default=None),
        click.option("--group", default=None),
    ):
        fn = opt(fn)
    return fn


@log.command("list")
@click.option("--page", "-p", type=int, default=1)
@click.option("--page-size", "-s", type=int, default=10)
@_log_filter_opts
@click.pass_context
def log_list(ctx, page, page_size, **filters):
    state = ctx.obj
    try:
        with state.client() as c:
            env = log_mod.list_logs(c, page=page, page_size=page_size, **filters)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_list(env, json_mode=state.json_mode, skin=state.skin, columns=LOG_COLS, title="Logs")


@log.command("self")
@click.option("--page", "-p", type=int, default=1)
@click.option("--page-size", "-s", type=int, default=10)
@_log_filter_opts
@click.pass_context
def log_self(ctx, page, page_size, **filters):
    state = ctx.obj
    try:
        with state.client() as c:
            env = log_mod.list_self_logs(c, page=page, page_size=page_size, **filters)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_list(env, json_mode=state.json_mode, skin=state.skin, columns=LOG_COLS, title="My logs")


@log.command("stat")
@_log_filter_opts
@click.pass_context
def log_stat(ctx, **filters):
    state = ctx.obj
    try:
        with state.client() as c:
            env = log_mod.logs_stat(c, **filters)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_single(env, json_mode=state.json_mode, skin=state.skin,
                  fields=[("quota", "Quota"), ("rpm", "RPM"), ("tpm", "TPM")], title="Stats")


@log.command("raw")
@_raw_options
def log_raw(ctx, method, path, params, body_file):
    _raw(ctx, method, path, params, body_file)


# ── model ─────────────────────────────────────────────────────────────────

@cli.group()
def model():
    """Model registry (metadata)."""


@model.command("list")
@click.option("--page", "-p", type=int, default=1)
@click.option("--page-size", "-s", type=int, default=10)
@click.pass_context
def model_list(ctx, page, page_size):
    state = ctx.obj
    try:
        with state.client() as c:
            env = model_mod.list_models(c, page=page, page_size=page_size)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_list(env, json_mode=state.json_mode, skin=state.skin, columns=MODEL_COLS, title="Models")


@model.command("get")
@click.argument("model_id", type=int)
@click.pass_context
def model_get(ctx, model_id):
    state = ctx.obj
    try:
        with state.client() as c:
            env = model_mod.get_model(c, model_id)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_single(env, json_mode=state.json_mode, skin=state.skin,
                  fields=[("id", "ID"), ("model_name", "Model"), ("description", "Description"),
                          ("vendor_id", "Vendor"), ("status", "Status")], title=f"Model {model_id}")


@model.command("search")
@click.argument("keyword")
@click.pass_context
def model_search(ctx, keyword):
    state = ctx.obj
    try:
        with state.client() as c:
            env = model_mod.search_models(c, keyword)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_list(env, json_mode=state.json_mode, skin=state.skin, columns=MODEL_COLS, title="Models")


@model.command("create")
@click.option("--name", "model_name", required=True)
@click.option("--description", default=None)
@click.option("--vendor-id", type=int, default=None)
@click.option("--endpoints", default=None)
@click.option("--from-json", "from_json", type=click.Path(exists=True))
@click.pass_context
def model_create(ctx, model_name, description, vendor_id, endpoints, from_json):
    state = ctx.obj
    if from_json:
        with open(from_json, "r", encoding="utf-8") as f:
            m = json.load(f)
    else:
        m = {"model_name": model_name}
        if description is not None:
            m["description"] = description
        if vendor_id is not None:
            m["vendor_id"] = vendor_id
        if endpoints is not None:
            m["endpoints"] = endpoints
    try:
        with state.client() as c:
            env = model_mod.create_model(c, m, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_raw(env, json_mode=state.json_mode, skin=state.skin)


@model.command("update")
@click.option("--id", "model_id", type=int, required=True)
@click.option("--description", default=None)
@click.option("--status-only", is_flag=True, default=False)
@click.option("--from-json", "from_json", type=click.Path(exists=True))
@click.pass_context
def model_update(ctx, model_id, description, status_only, from_json):
    state = ctx.obj
    if from_json:
        with open(from_json, "r", encoding="utf-8") as f:
            m = json.load(f)
    else:
        m = {"id": model_id}
        if description is not None:
            m["description"] = description
    m["id"] = model_id
    try:
        with state.client() as c:
            env = model_mod.update_model(c, m, status_only=status_only, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_raw(env, json_mode=state.json_mode, skin=state.skin)


@model.command("delete")
@click.argument("model_id", type=int)
@click.pass_context
def model_delete(ctx, model_id):
    state = ctx.obj
    try:
        with state.client() as c:
            env = model_mod.delete_model(c, model_id, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_message(env, json_mode=state.json_mode, skin=state.skin, ok="Model deleted")


@model.command("missing")
@click.pass_context
def model_missing(ctx):
    state = ctx.obj
    try:
        with state.client() as c:
            env = model_mod.missing_models(c)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_raw(env, json_mode=state.json_mode, skin=state.skin)


@model.command("raw")
@_raw_options
def model_raw(ctx, method, path, params, body_file):
    _raw(ctx, method, path, params, body_file)


# ── option ────────────────────────────────────────────────────────────────

@cli.group()
def option():
    """System settings (root only)."""


@option.command("list")
@click.pass_context
def option_list(ctx):
    state = ctx.obj
    try:
        with state.client() as c:
            env = option_mod.list_options(c)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    data = env.get("data") if isinstance(env, dict) else None
    if state.json_mode:
        emit_json(env)
        return
    if isinstance(data, list):
        state.skin.table(["Key", "Value"], [[d.get("key", ""), d.get("value", "")] for d in data if isinstance(d, dict)])
    else:
        render_raw(env, json_mode=False, skin=state.skin)


@option.command("get")
@click.argument("key")
@click.pass_context
def option_get(ctx, key):
    state = ctx.obj
    try:
        with state.client() as c:
            env = option_mod.get_option(c, key)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_raw(env, json_mode=state.json_mode, skin=state.skin)


@option.command("set")
@click.argument("key")
@click.argument("value")
@click.pass_context
def option_set(ctx, key, value):
    state = ctx.obj
    parsed = _parse_scalar(value)
    try:
        with state.client() as c:
            env = option_mod.set_option(c, key, parsed, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_message(env, json_mode=state.json_mode, skin=state.skin, ok=f"Set {key}")


def _parse_scalar(value: str):
    """Coerce a CLI string into bool/int/float/str for PUT /api/option/."""
    low = value.lower()
    if low in ("true", "false"):
        return low == "true"
    try:
        if "." in value:
            return float(value)
        return int(value)
    except ValueError:
        return value


# ── redemption ────────────────────────────────────────────────────────────

@cli.group()
def redemption():
    """Redemption codes (admin)."""


@redemption.command("list")
@click.option("--page", "-p", type=int, default=1)
@click.option("--page-size", "-s", type=int, default=10)
@click.pass_context
def redemption_list(ctx, page, page_size):
    state = ctx.obj
    try:
        with state.client() as c:
            env = redemption_mod.list_redemptions(c, page=page, page_size=page_size)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_list(env, json_mode=state.json_mode, skin=state.skin, columns=REDEMPTION_COLS, title="Redemptions")


@redemption.command("get")
@click.argument("redemption_id", type=int)
@click.pass_context
def redemption_get(ctx, redemption_id):
    state = ctx.obj
    try:
        with state.client() as c:
            env = redemption_mod.get_redemption(c, redemption_id)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_single(env, json_mode=state.json_mode, skin=state.skin,
                  fields=[("id", "ID"), ("name", "Name"), ("key", "Key"), ("status", "Status"),
                          ("quota", "Quota")], title=f"Redemption {redemption_id}")


@redemption.command("search")
@click.argument("keyword")
@click.pass_context
def redemption_search(ctx, keyword):
    state = ctx.obj
    try:
        with state.client() as c:
            env = redemption_mod.search_redemptions(c, keyword)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_list(env, json_mode=state.json_mode, skin=state.skin, columns=REDEMPTION_COLS, title="Redemptions")


@redemption.command("create")
@click.option("--name", required=True)
@click.option("--quota", type=int, required=True)
@click.option("--count", type=int, default=1)
@click.option("--expired-time", type=int, default=0, help="Unix ts; 0 = never.")
@click.pass_context
def redemption_create(ctx, name, quota, count, expired_time):
    state = ctx.obj
    try:
        with state.client() as c:
            env = redemption_mod.create_redemption(
                c, {"name": name, "quota": quota, "count": count, "expired_time": expired_time},
                dry_run=state.dry_run,
            )
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_raw(env, json_mode=state.json_mode, skin=state.skin)


@redemption.command("delete")
@click.argument("redemption_id", type=int)
@click.pass_context
def redemption_delete(ctx, redemption_id):
    state = ctx.obj
    try:
        with state.client() as c:
            env = redemption_mod.delete_redemption(c, redemption_id, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_message(env, json_mode=state.json_mode, skin=state.skin, ok="Redemption deleted")


@redemption.command("delete-invalid")
@click.pass_context
def redemption_delete_invalid(ctx):
    state = ctx.obj
    try:
        with state.client() as c:
            env = redemption_mod.delete_invalid_redemptions(c, dry_run=state.dry_run)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    render_message(env, json_mode=state.json_mode, skin=state.skin)


# ── group ─────────────────────────────────────────────────────────────────

@cli.group(name="group")
def group_grp():
    """User groups."""


@group_grp.command("list")
@click.pass_context
def group_list(ctx):
    state = ctx.obj
    try:
        with state.client() as c:
            env = group_mod.list_groups(c)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    data = env.get("data") if isinstance(env, dict) else None
    if state.json_mode:
        emit_json(env)
        return
    if isinstance(data, list):
        state.skin.table(["Group"], [[g] for g in data])
    else:
        render_raw(env, json_mode=False, skin=state.skin)


@group_grp.command("ratio")
@click.pass_context
def group_ratio(ctx):
    state = ctx.obj
    try:
        with state.client() as c:
            env = group_mod.group_ratios(c)
    except (NewApiError, ConnectionError_) as e:
        _fail(state, e)
    data = env.get("data") if isinstance(env, dict) else None
    if state.json_mode:
        emit_json(env)
        return
    if isinstance(data, dict):
        state.skin.table(["Group", "Ratio", "Desc"],
                         [[k, (v or {}).get("ratio", ""), (v or {}).get("desc", "")] for k, v in data.items()])
    else:
        render_raw(env, json_mode=False, skin=state.skin)


# ── history ───────────────────────────────────────────────────────────────

@cli.command()
@click.pass_context
def history(ctx):
    """Show recent command history."""
    state = ctx.obj
    entries = session_mod.load_history()
    if state.json_mode:
        emit_json({"entries": entries})
        return
    if not entries:
        state.skin.info("(no history)")
        return
    state.skin.table(["#", "Command", "Reversible"],
                     [[str(i), e.get("command", ""), "yes" if e.get("inverse") else "no"]
                      for i, e in enumerate(entries)])


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
