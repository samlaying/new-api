# ocr-adapter

A stdlib-only Python shim that exposes **OCR.space** behind an OpenAI
`chat/completions` contract, so new-api can use OCR as a model (`ocr-space`)
with the real OCR.space key locked inside the container.

## What it does

- `POST /v1/chat/completions` — reads `image_url` parts from the OpenAI request
  (a URL, or a `data:image/...;base64,...` body), calls
  `https://api.ocr.space/parse/image`, returns `ParsedText` as
  `choices[0].message.content`. Supports `stream: true`. Multiple images are
  OCR'd in order and joined with a blank line.
- `GET /healthz` — `{"status":"ok"}` liveness probe.

## Configuration (env)

| Var | Required | Description |
|-----|----------|-------------|
| `OCR_SPACE_API_KEY` | yes | OCR.space API key (sent as the `apikey` header). |
| `ADAPTER_TOKEN` | no | If set, requests must carry `Authorization: Bearer <ADAPTER_TOKEN>`. Use this as the new-api channel key. |
| `PORT` | no | Listen port (default `8000`). |

## Run locally

```bash
cd agent-harness/ocr_adapter
OCR_SPACE_API_KEY=K... ADAPTER_TOKEN=secret python app.py
```

Smoke test (uses a public sample image):

```bash
curl -s localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer secret" -H "Content-Type: application/json" \
  -d '{"model":"ocr-space","messages":[{"role":"user","content":[{"type":"image_url","image_url":{"url":"https://ocr.space/Content/images/assets/OCR.ABBRCD.1.png"}}]}]}'
```

## Tests

No network, no dependencies beyond pytest:

```bash
cd agent-harness/ocr_adapter && python -m pytest test_app.py -v
```

## Deploy (RackNerd)

Run as a container on the existing `new-api-network`; no host port is mapped, so
the OCR.space key never leaves the Docker network. See the deployment steps in
`docs/superpowers/plans/2026-06-30-ocr-space-adapter.md` (Tasks 8–10) and the
channel registration that points new-api at `http://ocr-adapter:8000`.

## Billing note

OCR is billed per image, not per token. The adapter returns a token count equal
to the text length for informative logs, but real billing is meaningless — run
the gateway in self-use mode (`SelfUseModeEnabled=true`) so OCR traffic is free.
