"""Images for page builder Image lines: save an uploaded picture into site/img/.

Every picture is checked by opening it (jpg, png, gif, webp only), turned upright,
shrunk to at most MAX_SIDE pixels, and saved again without its metadata (EXIF, GPS
location), because the site is public on GitHub. Animated GIFs are kept as uploaded
(GIFs carry no EXIF). Pictures are never deleted, so pages that use them keep working.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import logging
import re
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

log = logging.getLogger(__name__)

IMG_DIR = "img"                       # in site/
MAX_SIDE = 1920                       # pixels
MAX_UPLOAD = 25_000_000               # bytes, before resizing
FORMATS = {"JPEG": ".jpg", "PNG": ".png", "GIF": ".gif", "WEBP": ".webp"}
EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp")
SRC = re.compile(r"img/[a-z0-9][a-z0-9_-]{0,60}\.(?:jpg|jpeg|png|gif|webp)")


def _stem(name: str) -> str:
    """'My Chart (1).JPG' -> 'my_chart_1'."""
    stem = Path(name).stem.lower()
    return re.sub(r"[^a-z0-9]+", "_", stem).strip("_")[:40] or "image"


def _process(raw: bytes) -> tuple[bytes, str, tuple[int, int]]:
    """Picture bytes -> (cleaned bytes, extension, (width, height))."""
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError("This file is not a picture that can be read") from None
    fmt = img.format
    if fmt not in FORMATS:
        raise ValueError("Pictures must be JPG, PNG, GIF or WEBP")
    if fmt == "GIF" and getattr(img, "is_animated", False):
        return raw, ".gif", img.size
    img = ImageOps.exif_transpose(img)
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    if fmt == "JPEG":
        img.convert("RGB").save(out, "JPEG", quality=85, optimize=True)
    elif fmt == "WEBP":
        img.save(out, "WEBP", quality=85)
    elif fmt == "PNG":
        img.save(out, "PNG", optimize=True)
    else:
        img.save(out, "GIF")
    return out.getvalue(), FORMATS[fmt], img.size


def save_upload(site_dir: Path, name: str, data: str) -> dict[str, object]:
    """Save a data-URL / base64 picture into site/img/; return {src, width, height}.

    The same picture uploaded twice reuses the first file; a different picture
    with a name already used gets _2, _3 ... added.
    """
    payload = data.split(",", 1)[1] if data.startswith("data:") else data
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("The picture could not be read") from None
    if not raw:
        raise ValueError("The picture is empty")
    if len(raw) > MAX_UPLOAD:
        raise ValueError(f"Pictures must be under {MAX_UPLOAD // 1_000_000} MB")
    cleaned, ext, (width, height) = _process(raw)

    folder = site_dir / IMG_DIR
    folder.mkdir(exist_ok=True)
    digest = hashlib.sha256(cleaned).digest()
    stem = _stem(name)
    n = 1
    while True:
        target = folder / f"{stem}{'' if n == 1 else f'_{n}'}{ext}"
        if not target.exists():
            target.write_bytes(cleaned)
            log.info("Image saved: %s (%sx%s, from %s)", target.name, width, height, name)
            break
        if hashlib.sha256(target.read_bytes()).digest() == digest:
            log.info("Image already in img/: %s", target.name)
            break
        n += 1
    return {"src": f"{IMG_DIR}/{target.name}", "width": width, "height": height}
