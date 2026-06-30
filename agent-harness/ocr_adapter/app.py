"""OCR.space -> OpenAI chat/completions shim (stdlib only).

Serves POST /v1/chat/completions: pulls image_url parts (URL or data: base64)
from the OpenAI chat request, calls OCR.space /parse/image, and returns
ParsedText as choices[0].message.content.
"""

from __future__ import annotations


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
