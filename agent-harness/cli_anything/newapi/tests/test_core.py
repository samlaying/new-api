"""Unit tests — synthetic data, in-process mock HTTP, no external deps."""

from __future__ import annotations

import json

import httpx
import pytest

from cli_anything.newapi.core import (
    account,
    channel as channel_mod,
    group as group_mod,
    log as log_mod,
    model as model_mod,
    option as option_mod,
    redemption as redemption_mod,
    token as token_mod,
    user as user_mod,
)
from cli_anything.newapi.core.connection import (
    Config,
    Profile,
    _locked_save_json,
    mask_token,
    resolve_connection,
)
from cli_anything.newapi.utils import output
from cli_anything.newapi.utils.newapi_backend import NewApiClient, NewApiError
from cli_anything.newapi.utils.repl_skin import ReplSkin

SKIN = ReplSkin("newapi", version="0.0.0-test")
SKIN._color = False  # deterministic, no ANSI


# ── backend ───────────────────────────────────────────────────────────────

class TestBackend:
    def test_auth_headers_attached(self, backend):
        backend.client.get("/api/channel/")
        c = backend.last
        assert c.auth == "tok-secret"
        assert c.user_header == "1"

    def test_get_returns_full_envelope(self, backend):
        backend.route("GET", "/api/channel/3", data={"success": True, "data": {"id": 3}})
        env = backend.client.get("/api/channel/3")
        assert env["success"] is True
        assert env["data"]["id"] == 3

    def test_data_returns_data_only(self, backend):
        backend.route("GET", "/api/x", data={"success": True, "data": [1, 2]})
        assert backend.client.data("GET", "/api/x") == [1, 2]

    def test_error_envelope_raises(self, backend):
        backend.route("POST", "/api/channel/", data={"success": False, "message": "boom"})
        with pytest.raises(NewApiError) as ei:
            backend.client.post("/api/channel/", json_body={})
        assert "boom" in str(ei.value)
        assert ei.value.path == "/api/channel/"
        assert ei.value.method == "POST"

    def test_http_5xx_raises(self, backend):
        backend.route("GET", "/api/x", data={"success": False, "message": "down"}, status=500)
        with pytest.raises(NewApiError):
            backend.client.get("/api/x")

    def test_non_json_response_raises(self, backend):
        def handler(request):
            return httpx.Response(502, text="<html>bad gateway</html>")
        client = NewApiClient("https://t", "t", 1, transport=httpx.MockTransport(handler))
        with pytest.raises(NewApiError) as ei:
            client.get("/api/x")
        assert "Non-JSON" in str(ei.value)

    def test_dry_run_sentinel_no_request(self, backend):
        env = backend.client.post("/api/channel/", json_body={"a": 1}, dry_run=True)
        assert env["dry_run"] is True
        assert env["request"]["path"] == "/api/channel/"
        assert backend.calls == []  # nothing sent

    def test_constructor_validation(self):
        with pytest.raises(ValueError):
            NewApiClient("", "t", 1)
        with pytest.raises(ValueError):
            NewApiClient("https://t", "", 1)
        with pytest.raises(ValueError):
            NewApiClient("https://t", "t", "")


# ── connection ────────────────────────────────────────────────────────────

class TestConnection:
    def test_profile_roundtrip(self, isolated_config):
        cfg = Config.load()
        cfg.upsert(Profile("prod", "https://gw", "secret", 7, username="root"))
        cfg.save()
        cfg2 = Config.load()
        assert cfg2.active == "prod"
        p = cfg2.get("prod")
        assert p.base_url == "https://gw" and p.access_token == "secret" and p.user_id == 7

    def test_locked_save_creates_file(self, isolated_config):
        path = str(isolated_config)
        _locked_save_json(path, {"x": 1})
        with open(path) as f:
            assert json.load(f) == {"x": 1}

    def test_resolve_flags_win(self, isolated_config, monkeypatch):
        # profile present, env present, but explicit flags must win
        cfg = Config.load()
        cfg.upsert(Profile("p", "https://profile", "ptok", 2))
        cfg.save()
        monkeypatch.setenv("NEW_API_BASE_URL", "https://env")
        monkeypatch.setenv("NEW_API_ACCESS_TOKEN", "etok")
        monkeypatch.setenv("NEW_API_USER_ID", "3")
        conn = resolve_connection(base_url="https://flag", access_token="ftok", user_id=1)
        assert (conn.base_url, conn.access_token, str(conn.user_id)) == ("https://flag", "ftok", "1")

    def test_resolve_profile_when_no_flags(self, isolated_config):
        cfg = Config.load()
        cfg.upsert(Profile("p", "https://profile", "ptok", 2))
        cfg.save()
        conn = resolve_connection()
        assert conn.source == "profile:p"

    def test_resolve_env_fallback(self, isolated_config, monkeypatch):
        monkeypatch.setenv("NEW_API_BASE_URL", "https://env")
        monkeypatch.setenv("NEW_API_ACCESS_TOKEN", "etok")
        monkeypatch.setenv("NEW_API_USER_ID", "9")
        conn = resolve_connection()
        assert conn.base_url == "https://env" and conn.source == "env"

    def test_resolve_raises_when_nothing(self, isolated_config):
        with pytest.raises(Exception):
            resolve_connection()

    def test_mask_token(self):
        assert mask_token("abcdefghijklmnop") == "abcd…***********"
        assert mask_token("") == ""
        assert mask_token("ab") == "**"


# ── output ────────────────────────────────────────────────────────────────

class TestOutput:
    def test_render_list_json(self, capsys):
        env = {"success": True, "data": {"items": [{"id": 1, "name": "a"}], "total": 1,
                                          "page": 1, "page_size": 10}}
        output.render_list(env, json_mode=True, skin=SKIN, columns=[("id", "ID"), ("name", "Name")])
        out = capsys.readouterr().out
        assert json.loads(out) == env

    def test_render_list_table(self, capsys):
        env = {"success": True, "data": {"items": [{"id": 1, "name": "a"}], "total": 1}}
        output.render_list(env, json_mode=False, skin=SKIN, columns=[("id", "ID"), ("name", "Name")])
        out = capsys.readouterr().out
        assert "ID" in out and "Name" in out and "a" in out

    def test_render_single_table(self, capsys):
        env = {"success": True, "data": {"id": 5, "name": "n"}}
        output.render_single(env, json_mode=False, skin=SKIN, fields=[("id", "ID")])
        assert "5" in capsys.readouterr().out

    def test_dry_run_render(self, capsys):
        env = {"success": True, "dry_run": True, "data": None,
               "request": {"method": "POST", "path": "/api/channel/", "body": {"x": 1}}}
        output.render_raw(env, json_mode=False, skin=SKIN)
        out = capsys.readouterr().out
        assert "DRY-RUN" in out and "/api/channel/" in out


# ── domain: channel ───────────────────────────────────────────────────────

class TestChannel:
    def test_list(self, backend):
        channel_mod.list_channels(backend.client, page=2, page_size=5, status="enabled", type=1)
        c = backend.last
        assert c.method == "GET" and c.path == "/api/channel/"
        assert c.params == {"p": "2", "page_size": "5", "status": "enabled", "type": "1"}

    def test_get(self, backend):
        channel_mod.get_channel(backend.client, 5)
        assert backend.last.path == "/api/channel/5"

    def test_search(self, backend):
        channel_mod.search_channels(backend.client, "openai")
        assert backend.last.params == {"keyword": "openai"}

    def test_create(self, backend):
        channel_mod.create_channel(backend.client, {"name": "n", "type": 1, "key": "k"}, mode="single")
        c = backend.last
        assert c.method == "POST" and c.path == "/api/channel/"
        assert c.body["mode"] == "single"
        assert c.body["channel"]["key"] == "k"

    def test_update(self, backend):
        channel_mod.update_channel(backend.client, {"id": 5, "name": "n"})
        c = backend.last
        assert c.method == "PUT" and c.body["id"] == 5

    def test_set_status(self, backend):
        channel_mod.set_channel_status(backend.client, 5, 2)
        assert backend.last.method == "POST" and backend.last.path == "/api/channel/5/status"
        assert backend.last.body == {"status": 2}

    def test_test_channel(self, backend):
        channel_mod.test_channel(backend.client, 5, model="gpt-4o-mini")
        assert backend.last.path == "/api/channel/test/5"
        assert backend.last.params == {"model": "gpt-4o-mini"}

    def test_balance(self, backend):
        channel_mod.update_channel_balance(backend.client, 5)
        assert backend.last.path == "/api/channel/update_balance/5"

    def test_copy(self, backend):
        channel_mod.copy_channel(backend.client, 5, suffix="(copy)", reset_balance=False)
        c = backend.last
        assert c.method == "POST" and c.path == "/api/channel/copy/5"
        assert c.params == {"reset_balance": "false", "suffix": "(copy)"}

    def test_delete(self, backend):
        channel_mod.delete_channel(backend.client, 5)
        assert backend.last.method == "DELETE" and backend.last.path == "/api/channel/5"

    def test_delete_batch(self, backend):
        channel_mod.delete_channels_batch(backend.client, [1, 2, 3])
        c = backend.last
        assert c.method == "POST" and c.path == "/api/channel/batch"
        assert c.body == {"ids": [1, 2, 3]}


# ── domain: user ──────────────────────────────────────────────────────────

class TestUser:
    def test_list(self, backend):
        user_mod.list_users(backend.client, page=1, page_size=10)
        assert backend.last.params == {"p": "1", "page_size": "10"}

    def test_create(self, backend):
        user_mod.create_user(backend.client, {"username": "u", "password": "p"})
        assert backend.last.method == "POST" and backend.last.path == "/api/user/"
        assert backend.last.body["username"] == "u"

    def test_manage(self, backend):
        user_mod.manage_user(backend.client, 4, "add_quota", value=100, mode="add")
        assert backend.last.path == "/api/user/manage"
        assert backend.last.body == {"id": 4, "action": "add_quota", "value": 100, "mode": "add"}

    def test_delete(self, backend):
        user_mod.delete_user(backend.client, 4)
        assert backend.last.method == "DELETE" and backend.last.path == "/api/user/4"


# ── domain: token ─────────────────────────────────────────────────────────

class TestToken:
    def test_list(self, backend):
        token_mod.list_tokens(backend.client)
        assert backend.last.path == "/api/token/"

    def test_create(self, backend):
        token_mod.create_token(backend.client, {"name": "n", "remain_quota": 500})
        assert backend.last.method == "POST" and backend.last.body["remain_quota"] == 500

    def test_get_key(self, backend):
        token_mod.get_token_key(backend.client, 9)
        assert backend.last.method == "POST" and backend.last.path == "/api/token/9/key"

    def test_delete_batch(self, backend):
        token_mod.delete_tokens_batch(backend.client, [1, 2])
        assert backend.last.path == "/api/token/batch" and backend.last.body == {"ids": [1, 2]}


# ── domain: log ───────────────────────────────────────────────────────────

class TestLog:
    def test_list_filters(self, backend):
        log_mod.list_logs(backend.client, page=2, type=2, model_name="gpt-4o", channel=7, username="u")
        c = backend.last
        assert c.path == "/api/log/"
        assert c.params["type"] == "2" and c.params["model_name"] == "gpt-4o"
        assert c.params["channel"] == "7" and c.params["username"] == "u"

    def test_self_drops_username_channel(self, backend):
        log_mod.list_self_logs(backend.client, username="u", channel=7, model_name="gpt-4o")
        p = backend.last.params
        assert "username" not in p and "channel" not in p
        assert p["model_name"] == "gpt-4o"

    def test_stat(self, backend):
        log_mod.logs_stat(backend.client, type=2)
        assert backend.last.path == "/api/log/stat" and backend.last.params["type"] == "2"


# ── domain: model / option / redemption / group ──────────────────────────

class TestMiscDomains:
    def test_model_create(self, backend):
        model_mod.create_model(backend.client, {"model_name": "gpt-4o"})
        assert backend.last.method == "POST" and backend.last.path == "/api/models/"
        assert backend.last.body["model_name"] == "gpt-4o"

    def test_model_missing(self, backend):
        model_mod.missing_models(backend.client)
        assert backend.last.path == "/api/models/missing"

    def test_option_set(self, backend):
        option_mod.set_option(backend.client, "ModelPrice", {"gpt-4o": 0.001})
        c = backend.last
        assert c.method == "PUT" and c.path == "/api/option/"
        assert c.body == {"key": "ModelPrice", "value": {"gpt-4o": 0.001}}

    def test_option_get_filters(self, backend):
        backend.route("GET", "/api/option/",
                      data={"success": True, "data": [{"key": "ModelPrice", "value": "1"},
                                                      {"key": "Other", "value": "2"}]})
        env = option_mod.get_option(backend.client, "ModelPrice")
        assert env["data"]["value"] == "1"

    def test_redemption_create(self, backend):
        redemption_mod.create_redemption(backend.client, {"name": "promo", "quota": 1000, "count": 3})
        c = backend.last
        assert c.method == "POST" and c.path == "/api/redemption/"
        assert c.body["count"] == 3

    def test_group_list(self, backend):
        group_mod.list_groups(backend.client)
        assert backend.last.path == "/api/group/"

    def test_group_ratio(self, backend):
        group_mod.group_ratios(backend.client)
        assert backend.last.path == "/api/user/groups"


# ── account bootstrap (mocked sequence) ───────────────────────────────────

class TestAccount:
    def test_bootstrap_root_sequence(self, monkeypatch):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append((request.method, request.url.path))
            if request.url.path == "/api/setup" and request.method == "GET":
                return httpx.Response(200, json={"success": True, "data": {"root_init": False}})
            if request.url.path == "/api/setup" and request.method == "POST":
                return httpx.Response(200, json={"success": True, "message": "ok"})
            if request.url.path == "/api/user/login":
                return httpx.Response(200, json={"success": True, "data": {"id": 1}})
            if request.url.path == "/api/user/token":
                return httpx.Response(200, json={"success": True, "data": "access-tok-xyz"})
            return httpx.Response(404, json={"success": False, "message": "no route"})

        transport = httpx.MockTransport(handler)
        real_client = httpx.Client
        monkeypatch.setattr(account.httpx, "Client", lambda *a, **k: real_client(*a, **{**k, "transport": transport}))

        result = account.bootstrap_root("https://gw", "root", "password1")
        assert result.access_token == "access-tok-xyz"
        assert result.user_id == 1
        assert result.created_root is True
        # sequence: setup GET, setup POST, login, token
        assert calls == [("GET", "/api/setup"), ("POST", "/api/setup"),
                         ("POST", "/api/user/login"), ("GET", "/api/user/token")]

    def test_server_status(self, monkeypatch):
        def handler(request):
            return httpx.Response(200, json={"success": True, "data": {"version": "v1"}})
        transport = httpx.MockTransport(handler)
        real_client = httpx.Client
        monkeypatch.setattr(account.httpx, "Client", lambda *a, **k: real_client(*a, **{**k, "transport": transport}))
        data = account.server_status("https://gw")
        assert data == {"version": "v1"}
