import app
import urllib.parse


def test_extract_images_url_and_data():
    msgs = [
        {"role": "user", "content": "read this"},
        {"role": "user", "content": [
            {"type": "text", "text": "what is here"},
            {"type": "image_url", "image_url": {"url": "https://x/a.png"}},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}},
        ]},
    ]
    assert list(app.extract_images(msgs)) == [
        ("url", "https://x/a.png"),
        ("data", "data:image/png;base64,QUJD"),
    ]


def test_data_image_flows_as_full_data_uri_to_ocr_space(monkeypatch):
    """Regression: OCR.space's base64Image field requires the FULL data URI
    (``data:image/png;base64,...``), not raw base64. extract_images must keep
    the prefix intact so call_ocr_space sends a valid Data URI upstream."""
    captured = {}

    class FakeResp:
        def read(self):
            return json.dumps({"ParsedResults": [{"ParsedText": "TXT"}]}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        captured["data"] = req.data.decode()
        return FakeResp()

    monkeypatch.setattr(app.urllib.request, "urlopen", fake_urlopen)
    msgs = [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}}]}]
    img = next(app.extract_images(msgs))
    app.call_ocr_space(img, "KEY")
    sent = urllib.parse.unquote_plus(captured["data"])
    assert "base64Image=data:image/png;base64,QUJD" in sent


def test_extract_images_ignores_text_only_and_empty():
    assert list(app.extract_images([{"role": "user", "content": "plain"}])) == []
    assert list(app.extract_images([{"role": "user", "content": []}])) == []
    assert list(app.extract_images([{"role": "user", "content": [
        {"type": "image_url", "image_url": {}},
    ]}])) == []


def test_parse_ocr_response_joins_multiple():
    payload = {"ParsedResults": [{"ParsedText": "Hello\r\n"}, {"ParsedText": "World"}]}
    assert app.parse_ocr_response(payload) == "Hello\nWorld"


def test_parse_ocr_response_preserves_internal_lines():
    payload = {"ParsedResults": [{"ParsedText": "Line1\r\nLine2\r\n"}]}
    assert app.parse_ocr_response(payload) == "Line1\nLine2"


def test_parse_ocr_response_empty():
    assert app.parse_ocr_response({}) == ""
    assert app.parse_ocr_response({"ParsedResults": []}) == ""


import json


def test_call_ocr_space_url_sends_apikey_and_field(monkeypatch):
    captured = {}

    class FakeResp:
        def read(self):
            return json.dumps({"ParsedResults": [{"ParsedText": "TXT"}]}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["apikey"] = req.headers.get("Apikey")
        captured["data"] = req.data.decode()
        return FakeResp()

    monkeypatch.setattr(app.urllib.request, "urlopen", fake_urlopen)
    text = app.call_ocr_space(("url", "https://img/a.png"), "KEY")
    assert text == "TXT"
    assert captured["url"] == app.OCR_SPACE_ENDPOINT
    assert captured["apikey"] == "KEY"
    assert "url=https%3A%2F%2Fimg%2Fa.png" in captured["data"]


def test_call_ocr_space_raises_on_processing_error(monkeypatch):
    class FakeResp:
        def read(self):
            return json.dumps(
                {"IsErroredOnProcessing": True, "ErrorMessage": ["boom"]}
            ).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(app.urllib.request, "urlopen", lambda req, timeout=None: FakeResp())
    try:
        app.call_ocr_space(("data", "QUJD"), "KEY")
    except RuntimeError as e:
        assert "boom" in str(e)
    else:
        raise AssertionError("expected RuntimeError")


def test_language_from_model():
    assert app.language_from_model("ocr-space") is None
    assert app.language_from_model("ocr-space-chs") == "chs"
    assert app.language_from_model("ocr-space-eng") == "eng"
    assert app.language_from_model("ocr-space-jpn") == "jpn"
    assert app.language_from_model("OCR-SPACE-CHS") == "chs"


def test_call_ocr_space_omits_language_by_default(monkeypatch):
    captured = {}

    class FakeResp:
        def read(self):
            return json.dumps({"ParsedResults": [{"ParsedText": "X"}]}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        captured["data"] = req.data.decode()
        return FakeResp()

    monkeypatch.setattr(app.urllib.request, "urlopen", fake_urlopen)
    app.call_ocr_space(("url", "https://img/a.png"), "KEY")
    assert "language=" not in captured["data"]


def test_call_ocr_space_sends_language_when_given(monkeypatch):
    captured = {}

    class FakeResp:
        def read(self):
            return json.dumps({"ParsedResults": [{"ParsedText": "X"}]}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        captured["data"] = req.data.decode()
        return FakeResp()

    monkeypatch.setattr(app.urllib.request, "urlopen", fake_urlopen)
    app.call_ocr_space(("url", "https://img/a.png"), "KEY", language="chs")
    assert "language=chs" in captured["data"]


def test_build_response_shape():
    resp = app.build_response("hi", "ocr-space")
    assert resp["object"] == "chat.completion"
    assert resp["model"] == "ocr-space"
    assert resp["id"].startswith("ocr-")
    assert resp["choices"][0]["message"]["role"] == "assistant"
    assert resp["choices"][0]["message"]["content"] == "hi"
    assert resp["choices"][0]["finish_reason"] == "stop"
    assert resp["usage"]["total_tokens"] == 2


def test_build_stream_chunks_ends_with_done():
    chunks = list(app.build_stream_chunks("hi", "ocr-space"))
    assert chunks[-1] == "data: [DONE]\n\n"
    assert all(c.startswith("data: ") for c in chunks)
    assert '"delta"' in "".join(chunks)


import threading
import urllib.request
import http.client


def _start_server(monkeypatch):
    monkeypatch.setattr(app, "call_ocr_space", lambda img, key, language=None: "OCR:" + img[0])
    server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def test_chat_completion_end_to_end(monkeypatch):
    server = _start_server(monkeypatch)
    port = server.server_address[1]
    body = json.dumps({"model": "ocr-space", "messages": [
        {"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJDREQ="}}
        ]}
    ]}).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=body, headers={"Content-Type": "application/json"},
    )
    resp = json.loads(urllib.request.urlopen(req).read())
    assert resp["choices"][0]["message"]["content"] == "OCR:data"
    server.shutdown()


def test_handler_passes_model_language_to_ocr(monkeypatch):
    captured = {}

    def fake_call(img, key, language=None):
        captured["language"] = language
        return "ok"

    monkeypatch.setattr(app, "call_ocr_space", fake_call)
    server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        body = json.dumps({"model": "ocr-space-chs", "messages": [
            {"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}}]}]}).encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/chat/completions",
            data=body, headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req).read()
    finally:
        server.shutdown()
    assert captured.get("language") == "chs"


def test_chat_completion_no_image_returns_placeholder(monkeypatch):
    server = _start_server(monkeypatch)
    port = server.server_address[1]
    body = json.dumps({"model": "ocr-space", "messages": [
        {"role": "user", "content": "just text"}
    ]}).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=body, headers={"Content-Type": "application/json"},
    )
    resp = json.loads(urllib.request.urlopen(req).read())
    assert resp["choices"][0]["message"]["content"] == "(no image in request)"
    server.shutdown()


def test_stream_response_end_to_end(monkeypatch):
    server = _start_server(monkeypatch)
    port = server.server_address[1]
    body = json.dumps({"stream": True, "messages": [
        {"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "https://x/a.png"}}
        ]}
    ]}).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=body, headers={"Content-Type": "application/json"},
    )
    raw = urllib.request.urlopen(req).read().decode()
    assert raw.endswith("data: [DONE]\n\n")
    assert "delta" in raw
    server.shutdown()


def test_adapter_token_enforced_when_set(monkeypatch):
    monkeypatch.setenv("ADAPTER_TOKEN", "secret")
    server = _start_server(monkeypatch)
    port = server.server_address[1]
    body = json.dumps({"messages": [{"role": "user", "content": "x"}]}).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=body, headers={"Content-Type": "application/json"},
    )
    try:
        urllib.request.urlopen(req)
    except urllib.error.HTTPError as e:
        assert e.code == 401
    else:
        raise AssertionError("expected 401")
    server.shutdown()


def test_bad_content_length_returns_400(monkeypatch):
    server = _start_server(monkeypatch)
    port = server.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port)
    try:
        conn.request("POST", "/v1/chat/completions", body=b"{}", headers={"Content-Length": "not-a-number"})
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 400
    finally:
        conn.close()
        server.shutdown()
