"""OCR.space -> OpenAI chat/completions shim (stdlib only).

Serves POST /v1/chat/completions: pulls image_url parts (URL or data: base64)
from the OpenAI chat request, calls OCR.space /parse/image, and returns
ParsedText as choices[0].message.content.
"""

from __future__ import annotations

import hmac
import json
import urllib.parse
import urllib.request
import itertools
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def extract_images(messages):
    """Yield ``(kind, value)`` for every image in an OpenAI messages list.

    ``kind`` is ``"url"`` (value = image URL) or ``"data"`` (value = the full
    ``data:image/...;base64,...`` Data URI — the prefix is kept intact because
    OCR.space's ``base64Image`` field requires a Data URI, not raw base64).
    Text-only content and empty URLs are skipped.
    """
    for message in messages or []:
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict) or part.get("type") != "image_url":
                continue
            url = (part.get("image_url") or {}).get("url", "")
            if not url:
                continue
            if url.startswith("data:"):
                yield ("data", url)
            else:
                yield ("url", url)


def parse_ocr_response(payload):
    """Turn an OCR.space JSON body into extracted text (CRLF normalized)."""
    texts = []
    for result in payload.get("ParsedResults") or []:
        if not isinstance(result, dict):
            continue
        text = (result.get("ParsedText") or "").replace("\r\n", "\n").strip()
        if text:
            texts.append(text)
    return "\n".join(texts)


OCR_SPACE_ENDPOINT = "https://api.ocr.space/parse/image"


def language_from_model(model):
    """Derive an OCR.space language code from the model name, or ``None``.

    ``ocr-space`` -> ``None`` (omit ``language``; OCR.space uses its default).
    ``ocr-space-chs`` -> ``"chs"``. OCR.space rejects ``"auto"`` (E201), so the
    default model must omit the field rather than send a sentinel.
    """
    parts = (model or "").lower().split("-")
    return parts[2] if len(parts) > 2 else None


def call_ocr_space(image, api_key, language=None):
    """Call OCR.space with one ``(kind, value)`` image; return extracted text.

    ``language`` is an OCR.space code (``eng``, ``chs``, …) or ``None`` to omit
    it. Raises ``RuntimeError`` if OCR.space reports a processing error.
    """
    kind, value = image
    fields = {"scale": "True"}
    if language:
        fields["language"] = language
    if kind == "url":
        fields["url"] = value
    else:
        fields["base64Image"] = value
    data = urllib.parse.urlencode(fields).encode("utf-8")
    req = urllib.request.Request(
        OCR_SPACE_ENDPOINT,
        data=data,
        headers={
            "apikey": api_key,
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if payload.get("IsErroredOnProcessing"):
        messages = payload.get("ErrorMessage") or ["OCR.space processing error"]
        raise RuntimeError("; ".join(messages))
    return parse_ocr_response(payload)


_seq = itertools.count(1)


def build_response(text, model):
    """Non-streaming OpenAI chat/completion response."""
    tokens = len(text)
    return {
        "id": f"ocr-{next(_seq)}",
        "object": "chat.completion",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 0,
            "completion_tokens": tokens,
            "total_tokens": tokens,
        },
    }


def build_stream_chunks(text, model):
    """Yield SSE ``data: ...`` lines for an OpenAI streaming response."""
    chunk_id = "ocr-stream"
    yield _sse({
        "id": chunk_id,
        "object": "chat.completion.chunk",
        "model": model,
        "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}],
    })
    yield _sse({
        "id": chunk_id,
        "object": "chat.completion.chunk",
        "model": model,
        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
    })
    yield "data: [DONE]\n\n"


def _sse(obj):
    return "data: " + json.dumps(obj) + "\n\n"


class Handler(BaseHTTPRequestHandler):
    server_version = "ocr-adapter/1.0"

    def _send_json(self, status, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, status, message):
        self._send_json(status, {"error": {"message": message, "type": "upstream_error"}})

    def do_POST(self):
        if self.path.split("?")[0] != "/v1/chat/completions":
            self._send_error(404, f"unknown path: {self.path}")
            return
        adapter_token = os.environ.get("ADAPTER_TOKEN", "")
        if adapter_token:
            auth = self.headers.get("Authorization", "")
            if not hmac.compare_digest(auth, f"Bearer {adapter_token}"):
                self._send_error(401, "invalid adapter token")
                return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._send_error(400, "invalid request body")
            return
        model = body.get("model", "ocr-space")
        language = language_from_model(model)
        images = list(extract_images(body.get("messages", [])))
        if not images:
            text = "(no image in request)"
        else:
            try:
                api_key = os.environ.get("OCR_SPACE_API_KEY", "")
                parts = [call_ocr_space(img, api_key, language=language) for img in images]
            except Exception as exc:
                self._send_error(502, f"OCR.space error: {exc}")
                return
            text = "\n\n".join(p for p in parts if p) or "(no text recognized)"
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for line in build_stream_chunks(text, model):
                self.wfile.write(line.encode("utf-8"))
            self.wfile.flush()
        else:
            self._send_json(200, build_response(text, model))

    def do_GET(self):
        if self.path.split("?")[0] == "/healthz":
            self._send_json(200, {"status": "ok"})
        else:
            self._send_error(404, f"unknown path: {self.path}")

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def main():
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    sys.stderr.write(f"ocr-adapter listening on :{port}\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()


if __name__ == "__main__":
    main()
