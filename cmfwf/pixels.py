"""LVGL pixel format codecs for CMF WFDL watch face resources.

Supported color formats (`cf`):
  - 1  : Raw JPEG (not LZ4-compressed; decode/passthrough supported)
  - 4  : RGB565 little-endian (2 bytes/px, LZ4-compressed)
  - 5  : RGB565 little-endian + 8-bit alpha (3 bytes/px, LZ4-compressed)
  - 13 : 4-bit alpha mask (0.5 byte/px, high nibble = even px, LZ4-compressed)
  - 14 : 8-bit alpha mask (1 byte/px, LZ4-compressed)
  - 24 : BGRA8888 (4 bytes/px, LZ4-compressed)
  - 28 : ETC2 RGBA8 (Watch 3 Pro, LZ4-compressed; size/passthrough supported)
"""

from __future__ import annotations

import io
from PIL import Image

from .lz4_codec import compress_block, decompress_block

CF_JPEG = 1
CF_RGB565 = 4
CF_RGB565_A8 = 5
CF_A4 = 13
CF_A8 = 14
CF_BGRA8888 = 24
CF_ETC2_RGBA8 = 28

CF_NAMES: dict[int, str] = {
    CF_JPEG: "JPEG",
    CF_RGB565: "RGB565",
    CF_RGB565_A8: "RGB565+A8",
    CF_A4: "A4",
    CF_A8: "A8",
    CF_BGRA8888: "BGRA8888",
    CF_ETC2_RGBA8: "ETC2_RGBA8",
}

_E5 = tuple((v * 255) // 31 for v in range(32))
_E6 = tuple((v * 255) // 63 for v in range(64))

# Precomputed lookup table: u16 RGB565 -> (R, G, B) bytes
_RGB565_TO_RGB: list[bytes] = [
    bytes((_E5[(c >> 11) & 0x1F], _E6[(c >> 5) & 0x3F], _E5[c & 0x1F]))
    for c in range(65536)
]


def expected_raw_size(cf: int, w: int, h: int) -> int | None:
    """Return expected uncompressed payload byte length for LZ4-backed formats."""
    if cf == CF_RGB565:
        return w * h * 2
    if cf == CF_RGB565_A8:
        return w * h * 3
    if cf == CF_A4:
        return (w * h + 1) >> 1
    if cf == CF_A8:
        return w * h
    if cf == CF_BGRA8888:
        return w * h * 4
    if cf == CF_ETC2_RGBA8:
        return ((w + 3) >> 2) * ((h + 3) >> 2) * 16
    return None


def decoded_ram_bytes(cf: int, w: int, h: int) -> int:
    """Return firmware ResFbHeap decoded RAM size (matches FMC `budget.ts`)."""
    if cf in (CF_JPEG, CF_RGB565):
        return w * h * 2
    if cf == CF_RGB565_A8:
        return w * h * 3
    if cf == CF_A4:
        return ((w + 1) >> 1) * h
    if cf == CF_A8:
        return w * h
    if cf == CF_BGRA8888:
        return w * h * 4
    if cf == CF_ETC2_RGBA8:
        return (((w + 3) >> 2) << 2) * (((h + 3) >> 2) << 2)
    return 0


def decode_resource_to_image(cf: int, w: int, h: int, data: bytes) -> Image.Image:
    """Decode a stored resource payload into a PIL RGBA image."""
    if cf == CF_JPEG:
        return Image.open(io.BytesIO(data)).convert("RGBA")

    want = expected_raw_size(cf, w, h)
    if want is None or cf == CF_ETC2_RGBA8:
        raise NotImplementedError(f"Decoding cf={cf} ({CF_NAMES.get(cf, 'unknown')}) is not supported")

    raw = decompress_block(data, want)
    n_px = w * h
    lut = _RGB565_TO_RGB

    if cf == CF_RGB565:
        out = bytearray(n_px * 3)
        o = 0
        for i in range(0, n_px * 2, 2):
            c = raw[i] | (raw[i + 1] << 8)
            out[o : o + 3] = lut[c]
            o += 3
        return Image.frombytes("RGB", (w, h), bytes(out)).convert("RGBA")

    if cf == CF_RGB565_A8:
        out = bytearray(n_px * 4)
        o = 0
        for i in range(0, n_px * 3, 3):
            c = raw[i] | (raw[i + 1] << 8)
            out[o : o + 3] = lut[c]
            out[o + 3] = raw[i + 2]
            o += 4
        return Image.frombytes("RGBA", (w, h), bytes(out))

    if cf == CF_A4:
        out = bytearray(n_px * 4)
        for i in range(n_px):
            nib = raw[i >> 1]
            a = (nib & 0x0F) if (i & 1) else (nib >> 4)
            o = i * 4
            out[o] = 255
            out[o + 1] = 255
            out[o + 2] = 255
            out[o + 3] = a * 17
        return Image.frombytes("RGBA", (w, h), bytes(out))

    if cf == CF_A8:
        out = bytearray(n_px * 4)
        for i in range(n_px):
            o = i * 4
            out[o] = 255
            out[o + 1] = 255
            out[o + 2] = 255
            out[o + 3] = raw[i]
        return Image.frombytes("RGBA", (w, h), bytes(out))

    if cf == CF_BGRA8888:
        out = bytearray(n_px * 4)
        for i in range(0, n_px * 4, 4):
            out[i] = raw[i + 2]
            out[i + 1] = raw[i + 1]
            out[i + 2] = raw[i]
            out[i + 3] = raw[i + 3]
        return Image.frombytes("RGBA", (w, h), bytes(out))

    raise ValueError(f"Unsupported color format cf={cf}")


def encode_image_to_resource(img: Image.Image, cf: int, *, prefer_c_lz4: bool = True) -> tuple[int, int, bytes]:
    """Encode a PIL Image into (w, h, stored_payload_bytes) for the given cf."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    if w <= 0 or h <= 0 or w > 2047 or h > 2047:
        raise ValueError(f"Image size {w}x{h} out of 11-bit WFDL header range (1..2047)")

    if cf == CF_JPEG:
        buf = io.BytesIO()
        rgba.convert("RGB").save(buf, format="JPEG", quality=92)
        return w, h, buf.getvalue()

    px = rgba.tobytes()
    n_px = w * h

    if cf == CF_RGB565:
        raw = bytearray(n_px * 2)
        o = 0
        for i in range(0, n_px * 4, 4):
            c = ((px[i] >> 3) << 11) | ((px[i + 1] >> 2) << 5) | (px[i + 2] >> 3)
            raw[o] = c & 0xFF
            raw[o + 1] = c >> 8
            o += 2
        return w, h, compress_block(raw, prefer_c_ext=prefer_c_lz4)

    if cf == CF_RGB565_A8:
        raw = bytearray(n_px * 3)
        o = 0
        for i in range(0, n_px * 4, 4):
            c = ((px[i] >> 3) << 11) | ((px[i + 1] >> 2) << 5) | (px[i + 2] >> 3)
            raw[o] = c & 0xFF
            raw[o + 1] = c >> 8
            raw[o + 2] = px[i + 3]
            o += 3
        return w, h, compress_block(raw, prefer_c_ext=prefer_c_lz4)

    if cf == CF_A4:
        raw = bytearray((n_px + 1) >> 1)
        for idx in range(n_px):
            a4 = px[idx * 4 + 3] >> 4
            if idx & 1:
                raw[idx >> 1] |= a4
            else:
                raw[idx >> 1] |= a4 << 4
        return w, h, compress_block(raw, prefer_c_ext=prefer_c_lz4)

    if cf == CF_A8:
        raw = bytearray(px[3::4])
        return w, h, compress_block(raw, prefer_c_ext=prefer_c_lz4)

    if cf == CF_BGRA8888:
        raw = bytearray(n_px * 4)
        for i in range(0, n_px * 4, 4):
            raw[i] = px[i + 2]
            raw[i + 1] = px[i + 1]
            raw[i + 2] = px[i]
            raw[i + 3] = px[i + 3]
        return w, h, compress_block(raw, prefer_c_ext=prefer_c_lz4)

    raise NotImplementedError(f"Encoding cf={cf} ({CF_NAMES.get(cf, 'unknown')}) is not supported")
