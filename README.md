# GMI × Genblaze

A two-stage media pipeline: a single click on **Generate** runs an image model on GMI Cloud, stores the result in your B2 bucket, then feeds that image back into a video model on GMI Cloud, and stores the clip too.

<p align="center">
  <img src="docs/demo.gif" width="420" alt="generated clip — man walking with German Shepherd at golden hour">
</p>

<p align="center">
  <img src="docs/screenshot.png" width="900" alt="GMI × Genblaze demo UI">
</p>

## Flow

```
Browser ──POST /api/image──► Flask ──► GMI Cloud (Seedream)
                                │
                                ├──► B2 (write image + manifest)
                                │
                                ◄── presigned URL
        ◄── { image_url } ─────┘
                  │
                  ▼ (auto-chains)
Browser ──POST /api/video──► Flask ──► GMI Cloud (Kling i2v, fed image_url)
                                │
                                ├──► B2 (write video + manifest)
                                │
                                ◄── presigned URL
        ◄── { video_url } ─────┘
```

## The pipeline (one step at a time)

```python
from genblaze_core import Pipeline, Modality, ObjectStorageSink, KeyStrategy
from genblaze_gmicloud import GMICloudImageProvider, GMICloudVideoProvider
from genblaze_s3 import S3StorageBackend

backend = S3StorageBackend.for_backblaze(
    "my-bucket", region="us-east-005",
    key_id=B2_KEY_ID, app_key=B2_APP_KEY,
)
sink = ObjectStorageSink(backend, key_strategy=KeyStrategy.HIERARCHICAL)

# Step 1 — image
run, _ = (Pipeline("img")
    .step(GMICloudImageProvider(api_key=GMI_KEY),
          model="seedream-4-0-250828",
          prompt="a man in a park with his German Shepherd",
          modality=Modality.IMAGE)
    .run(sink=sink))
image_asset = run.steps[0].assets[0]
image_url = backend.presigned_get(image_asset.key, expires_in=3600).url

# Step 2 — video, fed the image
run, _ = (Pipeline("vid")
    .step(GMICloudVideoProvider(api_key=GMI_KEY),
          model="kling-image2video-v2.1-master",
          prompt="dog wags tail, gentle camera push-in",
          modality=Modality.VIDEO,
          image=image_url, duration=5, aspect_ratio="16:9")
    .run(sink=sink))
video_url = backend.presigned_get(run.steps[0].assets[0].key, expires_in=3600).url
```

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

## Why presigned URLs

The B2 bucket is **private**. Direct S3 URLs return 403 in a browser. `presigned_get()` returns a `PresignedURL` dataclass — call `.url` to get the string. The signature in the query string lets the browser fetch the bytes without auth headers:

```python
signed = backend.presigned_get(key, expires_in=3600)  # PresignedURL
url    = signed.url                                    # str — give this to <img src>
```

## Wire-name compatibility shim

The SDK normalizes model ids to lowercase slugs (`kling-image2video-v2.1-master`) but GMI's API still requires the PascalCase form (`Kling-Image2Video-V2.1-Master`). The SDK stores the PascalCase form under `deprecated_aliases`. We patch `_submit_request` to use the alias on the wire:

```python
def patched(self, model, payload):
    spec = self._models.get(model)
    wire = next(iter(spec.deprecated_aliases), None) if spec else None
    return original_submit(self, wire or model, payload)
```

## Provenance

Every step persists a manifest alongside the asset (`<key>.json`) — sha256, prompt, model, parameters, timestamps. That's the value-add of running through Genblaze instead of a raw API call: every generated artifact is auditable and replayable.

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
| `.env.example` | Credential template |
| `docs/screenshot.png` | UI screenshot |
| `docs/demo.gif` | Sample generated clip |
