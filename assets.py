"""Downloads Roblox images by asset ID into ~/.cache/sober-cursor/.

Asset delivery has needed authentication since April 2025. With an Open Cloud
API key (scope legacy-asset:manage) we use apis.roblox.com. Without one we try
the old endpoint, which still serves a few assets to anyone.
Docs: https://create.roblox.com/docs/cloud/reference/domains/assetdelivery
"""

import gzip
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "sober-cursor"
WITH_KEY = "https://apis.roblox.com/asset-delivery-api/v1/assetId/{}"
WITHOUT_KEY = "https://assetdelivery.roblox.com/v1/assetId/{}"
MAX_BYTES = 20 * 1024 * 1024
MAGIC = {b"\x89PNG\r\n\x1a\n": ".png", b"\xff\xd8\xff": ".jpg"}
IMAGE_REF = re.compile(rb"(?:rbxassetid://|asset/?\?id=)(\d+)", re.I)


class AssetError(Exception):
    pass


class NeedsKey(AssetError):
    pass


def cached(asset_id):
    return next((p for ext in MAGIC.values()
                 if (p := CACHE / f"{asset_id}{ext}").exists()), None)


def fetch(asset_id, api_key=""):
    """Path of the image for an Image or Decal ID, downloading if needed."""
    if path := cached(asset_id):
        return path
    data = _download(asset_id, api_key)
    if data.startswith(b"<roblox"):
        # A decal is a small model file that points at its image.
        ref = IMAGE_REF.search(data)
        if not ref:
            raise AssetError("Not an image or decal")
        data = _download(int(ref[1]), api_key)
    ext = next((e for magic, e in MAGIC.items() if data.startswith(magic)), None)
    if not ext:
        raise AssetError("Not an image or decal")
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{asset_id}{ext}"
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path


def _download(asset_id, api_key):
    url = (WITH_KEY if api_key else WITHOUT_KEY).format(asset_id)
    body = _get(url, {"x-api-key": api_key} if api_key else {}, bool(api_key))
    try:
        reply = json.loads(body)
        location = reply.get("location")
    except (ValueError, AttributeError) as exc:
        raise AssetError("Unexpected reply from Roblox") from exc
    if not location:
        # Errors can also arrive with status 200.
        errors = reply.get("errors") or [{}]
        _fail(errors[0].get("code"), bool(api_key))
    host = urllib.parse.urlsplit(location)
    if host.scheme != "https" or not (host.hostname or "").endswith(".rbxcdn.com"):
        raise AssetError("Unexpected download address")
    return _get(location, {}, bool(api_key))  # the key never goes to the CDN


def _get(url, headers, has_key):
    try:
        with urllib.request.urlopen(
                urllib.request.Request(url, headers=headers), timeout=20) as reply:
            data = reply.read(MAX_BYTES + 1)
        if data.startswith(b"\x1f\x8b"):
            data = gzip.decompress(data)
    except urllib.error.HTTPError as exc:
        _fail(exc.code, has_key)
    except (OSError, EOFError) as exc:
        raise AssetError("Download failed") from exc
    if len(data) > MAX_BYTES:
        raise AssetError("Image too large")
    return data


def _fail(code, has_key):
    if code in (401, 403):
        if has_key:
            raise AssetError("API key rejected, or no access to this asset")
        raise NeedsKey("Needs an API key")
    if code == 404:
        raise AssetError("Asset not found")
    raise AssetError(f"Roblox error {code}" if code else "Download failed")
