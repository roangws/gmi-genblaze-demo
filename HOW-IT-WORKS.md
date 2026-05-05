# GMI × Genblaze — How it works

A two-stage media pipeline: a single click on **Generate** runs an image model on GMI Cloud, stores the result in your B2 bucket, then feeds that image back into a video model on GMI Cloud, and stores the clip too.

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

## Why presigned URLs

The B2 bucket is **private**. Direct S3 URLs return 403 in a browser. `presigned_get()` returns a `PresignedURL` dataclass — call `.url` to get the string. It carries a short-lived signature in the query string so the browser can fetch the bytes without auth headers.

```python
signed = backend.presigned_get(key, expires_in=3600)  # PresignedURL
url    = signed.url                                    # str — give this to <img src>
```

## Wire-name compatibility shim

The SDK normalizes model ids to lowercase slugs (`kling-image2video-v2.1-master`) but GMI's API still requires the PascalCase form (`Kling-Image2Video-V2.1-Master`). The SDK stores PascalCase under `deprecated_aliases`. We patch `_submit_request` to use the alias on the wire:

```python
def patched(self, model, payload):
    spec = self._models.get(model)
    wire = next(iter(spec.deprecated_aliases), None) if spec else None
    return original_submit(self, wire or model, payload)
```

## Provenance

Every step persists a manifest alongside the asset (`<key>.json`) — sha256, prompt, model, parameters, timestamps. That's the value-add of running through Genblaze instead of a raw API call: every generated artifact is auditable and replayable.
