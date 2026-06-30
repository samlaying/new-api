"""OCR.space -> OpenAI chat/completions shim (stdlib only).

Serves POST /v1/chat/completions: pulls image_url parts (URL or data: base64)
from the OpenAI chat request, calls OCR.space /parse/image, and returns
ParsedText as choices[0].message.content.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
import itertools


def extract_images(messages):
    """Yield ``(kind, value)`` for every image in an OpenAI messages list.

    ``kind`` is ``"url"`` (value = image URL) or ``"data"`` (value = raw base64
    body, data-URL prefix stripped). Text-only content and empty URLs are skipped.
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
                _, _, b64 = url.partition(",")
                yield ("data", b64)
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


def call_ocr_space(image, api_key, language="auto"):
    """Call OCR.space with one ``(kind, value)`` image; return extracted text.

    Raises ``RuntimeError`` if OCR.space reports a processing error.
    """
    kind, value = image
    fields = {"language": language, "scale": "True"}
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
