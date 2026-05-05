import os
import traceback
from flask import Flask, render_template, request, jsonify

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

app = Flask(__name__)

DEFAULT_PROMPT = "a man walking in a sunny park with his German Shepherd, photorealistic, golden hour"
DEFAULT_MOTION = "the dog wags its tail, gentle camera push-in"

IMAGE_MODEL = "seedream-4-0-250828"
VIDEO_MODEL = "kling-image2video-v2.1-master"


def _patch_gmi_model_names():
    """GMI API still requires PascalCase model ids (e.g. Kling-Image2Video-V2.1-Master)
    but the SDK normalizes to lowercase slugs. Translate at submit time."""
    from genblaze_gmicloud import _base
    from genblaze_gmicloud._base import (
        ProviderError, SubmitResult, unwrap_error_body,
        map_gmicloud_error, retry_after_from_response,
    )
    if getattr(_base, "_patched", False):
        return

    def patched(self, model, payload):
        spec = self._models.get(model)
        wire_name = next(iter(spec.deprecated_aliases), None) if spec else None
        if not wire_name:
            wire_name = model  # unknown model — pass through verbatim
        client = self._get_http_client()
        resp = client.post("/requests", json={"model": wire_name, "payload": payload})
        if resp.status_code >= 400:
            inner = unwrap_error_body(resp.text)
            raise ProviderError(
                f"GMICloud submit failed ({resp.status_code}): {inner}",
                error_code=map_gmicloud_error(Exception(inner), resp.status_code),
                retry_after=retry_after_from_response(resp),
            )
        data = resp.json()
        return SubmitResult(prediction_id=data.get("request_id") or data.get("id"),
                            estimated_seconds=30.0)

    _base.GMICloudBase._submit_request = patched
    _base._patched = True


def _build_storage(b2_key_id, b2_app_key, b2_bucket, b2_region):
    from genblaze_core import ObjectStorageSink, KeyStrategy
    from genblaze_s3 import S3StorageBackend
    backend = S3StorageBackend.for_backblaze(
        b2_bucket, region=b2_region,
        key_id=b2_key_id, app_key=b2_app_key,
    )
    return backend, ObjectStorageSink(backend, key_strategy=KeyStrategy.HIERARCHICAL)


def _asset_url(backend, asset):
    """Return a working URL for an asset. The SDK's asset.url is sometimes the
    raw object URL which won't load from a private bucket — always re-sign.
    presigned_get returns a PresignedURL dataclass; we need .url for the string."""
    key = backend.key_from_url(asset.url) if hasattr(asset, "url") and asset.url else None
    if not key and hasattr(asset, "key"):
        key = asset.key
    if key:
        signed = backend.presigned_get(key, expires_in=3600)
        return signed.url if hasattr(signed, "url") else str(signed)
    return asset.url  # fallback


def _creds(data):
    return {
        "gmi_key": data.get("gmi_key") or os.environ.get("GMI_API_KEY"),
        "b2_key_id": data.get("b2_key_id") or os.environ.get("B2_KEY_ID"),
        "b2_app_key": data.get("b2_app_key") or os.environ.get("B2_APP_KEY"),
        "b2_bucket": data.get("b2_bucket") or os.environ.get("B2_BUCKET"),
        "b2_region": data.get("b2_region") or os.environ.get("B2_REGION") or "us-east-005",
    }


def _err(e):
    tb = traceback.format_exc()
    print("\n=== error ===\n" + tb, flush=True)
    return jsonify({"error": f"{type(e).__name__}: {e}"}), 500


@app.route("/")
def home():
    return render_template("index.html",
                           image_model=IMAGE_MODEL, video_model=VIDEO_MODEL)


@app.route("/api/image", methods=["POST"])
def api_image():
    data = request.get_json() or {}
    prompt = data.get("prompt") or DEFAULT_PROMPT
    c = _creds(data)

    if not (c["gmi_key"] and c["b2_bucket"]):
        return jsonify({
            "demo": True,
            "image_url": "https://images.unsplash.com/photo-1601758228041-f3b2795255f1?w=1280",
        })

    try:
        _patch_gmi_model_names()
        from genblaze_core import Pipeline, Modality
        from genblaze_gmicloud import GMICloudImageProvider

        backend, sink = _build_storage(c["b2_key_id"], c["b2_app_key"],
                                        c["b2_bucket"], c["b2_region"])
        run, _ = (
            Pipeline("image", chain=False)
            .step(GMICloudImageProvider(api_key=c["gmi_key"]),
                  model=IMAGE_MODEL, prompt=prompt, modality=Modality.IMAGE)
            .run(sink=sink, timeout=300, raise_on_failure=False)
        )
        step = run.steps[0]
        if not step.assets:
            err = getattr(step, "error", None) or "no assets returned"
            raise RuntimeError(f"Image step failed: {err}")

        asset = step.assets[0]
        url = _asset_url(backend, asset)
        key = backend.key_from_url(asset.url) if asset.url else getattr(asset, "key", None)
        print(f"[image] key={key} url={url[:120]}…", flush=True)
        return jsonify({"demo": False, "image_url": url, "image_key": key})
    except Exception as e:
        return _err(e)


@app.route("/api/video", methods=["POST"])
def api_video():
    data = request.get_json() or {}
    motion = data.get("motion") or DEFAULT_MOTION
    image_url = data.get("image_url")
    image_key = data.get("image_key")
    c = _creds(data)

    if not (c["gmi_key"] and c["b2_bucket"]):
        return jsonify({
            "demo": True,
            "video_url": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/ForBiggerJoyrides.mp4",
        })
    if not image_url:
        return jsonify({"error": "image_url required"}), 400

    try:
        _patch_gmi_model_names()
        from genblaze_core import Pipeline, Modality
        from genblaze_gmicloud import GMICloudVideoProvider

        backend, sink = _build_storage(c["b2_key_id"], c["b2_app_key"],
                                        c["b2_bucket"], c["b2_region"])

        # Re-sign the image URL fresh for GMI to fetch (the one sent to the
        # browser may have been issued earlier; play it safe).
        if image_key:
            signed = backend.presigned_get(image_key, expires_in=3600)
            img_for_gmi = signed.url if hasattr(signed, "url") else str(signed)
        else:
            img_for_gmi = image_url

        run, _ = (
            Pipeline("video", chain=False)
            .step(GMICloudVideoProvider(api_key=c["gmi_key"]),
                  model=VIDEO_MODEL, prompt=motion, modality=Modality.VIDEO,
                  image=img_for_gmi, duration=5, aspect_ratio="16:9")
            .run(sink=sink, timeout=600, raise_on_failure=False)
        )
        step = run.steps[0]
        if not step.assets:
            err = getattr(step, "error", None) or "no assets returned"
            raise RuntimeError(f"Video step failed: {err}")

        asset = step.assets[0]
        url = _asset_url(backend, asset)
        print(f"[video] url={url[:120]}…", flush=True)
        return jsonify({"demo": False, "video_url": url})
    except Exception as e:
        return _err(e)


if __name__ == "__main__":
    app.run(debug=True, port=8000, host="127.0.0.1")
