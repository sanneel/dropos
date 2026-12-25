"""Makes any photo one that Instagram accepts: JPEG, at most 1440 wide, between 4:5 and 1.91:1."""

import io

from PIL import Image, ImageOps

_TALL, _WIDE = 4 / 5, 1.91
_WIDTH = 1440


def for_instagram(data: bytes) -> bytes:
    """Raises when the bytes are not an image. Also drops the location a phone writes into the file."""
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P", "PA"):
        img = img.convert("RGBA")
        flat = Image.new("RGB", img.size, "white")
        flat.paste(img, mask=img.getchannel("A"))
        img = flat
    img = img.convert("RGB")
    img.thumbnail((_WIDTH * 2, _WIDTH * 2))
    width, height = img.size
    ratio = width / height
    if ratio < 0.7:
        img = ImageOps.pad(img, (round(height * _TALL) + 1, height), color="white")
    elif ratio < _TALL:
        img = ImageOps.fit(img, (width, int(width / _TALL)))
    elif ratio > _WIDE:
        img = ImageOps.pad(img, (width, round(width / _WIDE) + 1), color="white")
    if img.width > _WIDTH:
        img = img.resize((_WIDTH, round(img.height * _WIDTH / img.width)))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=88)
    return out.getvalue()


def small(data: bytes, side: int = 640) -> bytes:
    img = Image.open(io.BytesIO(data)).convert("RGB")
    img.thumbnail((side, side))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=80)
    return out.getvalue()
