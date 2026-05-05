# GMI × Genblaze Demo

Two-stage media pipeline running on [GMI Cloud](https://gmicloud.ai) via the [Genblaze SDK](https://github.com/backblaze-labs/genblaze): generate an image with Seedream, then animate it with Kling — both stored in a Backblaze B2 bucket with provenance manifests.

![styled in the spirit of gmicloud.ai](https://img.shields.io/badge/GMI-Cloud-ddea4d?style=flat-square&labelColor=000) ![Genblaze SDK](https://img.shields.io/badge/Genblaze-SDK-0066ff?style=flat-square&labelColor=000)

## Quick start

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install flask python-dotenv \
  "genblaze-core @ git+https://github.com/backblaze-labs/genblaze.git#subdirectory=libs/core" \
  "genblaze-gmicloud @ git+https://github.com/backblaze-labs/genblaze.git#subdirectory=libs/connectors/gmicloud" \
  "genblaze-s3 @ git+https://github.com/backblaze-labs/genblaze.git#subdirectory=libs/connectors/s3"

python app.py
# open http://localhost:8000
```

Paste your GMI key + B2 creds into the **Credentials** panel on the page (stored only in your browser's localStorage). Or set them via `.env` — see [`.env.example`](./.env.example).

## How it works

See [HOW-IT-WORKS.md](./HOW-IT-WORKS.md) for the architecture, code snippets, and the wire-name compatibility shim.

## Stack

- **Python 3.11+** + Flask (single file, ~150 lines)
- **Genblaze SDK** for the pipeline + manifests
- **GMI Cloud** for inference (`seedream-4-0-250828`, `kling-image2video-v2.1-master`)
- **Backblaze B2** for asset + manifest storage
- Vanilla HTML/CSS/JS frontend, styled after [gmicloud.ai](https://gmicloud.ai)

## Files

| File | Role |
|------|------|
| `app.py` | Flask backend — `/api/image` and `/api/video` endpoints |
| `templates/index.html` | Single-page UI with progressive image→video flow |
| `HOW-IT-WORKS.md` | Architecture + code walkthrough |
| `.env.example` | Credential template |
