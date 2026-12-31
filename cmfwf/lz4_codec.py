"""Raw LZ4 block codec with strict firmware end-of-block compliance.

CMF Watch Pro 2 / Watch 3 Pro firmware stores watch face textures as raw LZ4
blocks (no frame header, no uncompressed size prefix) and decodes them with
`LZ4_decompress_safe(src, dst, src_len, dst_capacity)`.

Firmware LZ4 end-of-block rules (critical — violating these makes the watch
reject the resource and render pitch black even if CRCs pass):
  1. The last sequence MUST be literals-only (no match token/offset after it).
  2. For inputs >= 13 bytes:
     - The last sequence MUST contain at least 5 literal bytes (`LAST_LITERALS`).
     - No match may start within the last 12 bytes (`MF_LIMIT`), and no match
       may extend into the last 5 bytes of the uncompressed output.
"""

from __future__ import annotations

import struct

MIN_MATCH = 4
LAST_LITERALS = 5
MF_LIMIT = 12
MAX_DISTANCE = 0xFFFF
_HASH_BITS = 14
_HASH_SIZE = 1 << _HASH_BITS
_HASH_MASK = _HASH_SIZE - 1
_PRIME = 2654435761


class LZ4Error(ValueError):
    """Raised on invalid or firmware-unsafe LZ4 block data."""


def _read_ext_len(src: bytes | memoryview, pos: int) -> tuple[int, int]:
    total = 0
    n = len(src)
    while True:
        if pos >= n:
            raise LZ4Error("LZ4 truncated extended length")
        b = src[pos]
        pos += 1
        total += b
        if b != 255:
            return total, pos


def decompress_block(src: bytes | bytearray | memoryview, expected_size: int | None = None) -> bytes:
    """Decode a raw LZ4 block (no frame header, no size prefix)."""
    mv = memoryview(src)
    n = len(mv)
    out = bytearray()
    i = 0
    while i < n:
        token = mv[i]
        i += 1
        lit_len = token >> 4
        if lit_len == 15:
            extra, i = _read_ext_len(mv, i)
            lit_len += extra
        if i + lit_len > n:
            raise LZ4Error(f"LZ4 literal run past end ({i + lit_len} > {n})")
        out.extend(mv[i : i + lit_len])
        i += lit_len
        if i >= n:
            break
        if i + 2 > n:
            raise LZ4Error("LZ4 truncated match offset")
        off = mv[i] | (mv[i + 1] << 8)
        i += 2
        if off == 0 or off > len(out):
            raise LZ4Error(f"LZ4 invalid match offset {off} at output pos {len(out)}")
        match_len = (token & 0x0F) + MIN_MATCH
        if (token & 0x0F) == 15:
            extra, i = _read_ext_len(mv, i)
            match_len += extra
        start = len(out) - off
        if match_len <= off:
            out.extend(out[start : start + match_len])
        else:
            for k in range(match_len):
                out.append(out[start + k])
        if expected_size is not None and len(out) > expected_size:
            raise LZ4Error(f"LZ4 output exceeded capacity ({len(out)} > {expected_size})")
    if expected_size is not None and len(out) != expected_size:
        raise LZ4Error(f"LZ4 output size mismatch ({len(out)} != {expected_size})")
    return bytes(out)


def validate_block(src: bytes | bytearray | memoryview, expected_size: int) -> None:
    """Strictly verify an LZ4 block against `LZ4_decompress_safe` firmware rules."""
    mv = memoryview(src)
    n = len(mv)
    if expected_size == 0:
        if n == 0 or (n == 1 and mv[0] == 0):
            return
        raise LZ4Error("LZ4 non-empty block for 0-byte output")
    if n == 0:
        raise LZ4Error("LZ4 empty block for non-empty output")

    out_pos = 0
    i = 0
    last_lit_len = 0
    ended_with_match = False

    while i < n:
        token = mv[i]
        i += 1
        lit_len = token >> 4
        if lit_len == 15:
            extra, i = _read_ext_len(mv, i)
            lit_len += extra
        if i + lit_len > n:
            raise LZ4Error(f"LZ4 literal run past end ({i + lit_len} > {n})")
        i += lit_len
        out_pos += lit_len
        if out_pos > expected_size:
            raise LZ4Error(f"LZ4 output exceeded expected size ({out_pos} > {expected_size})")

        if i == n:
            if (token & 0x0F) != 0:
                raise LZ4Error("LZ4 final sequence has non-zero match nibble")
            last_lit_len = lit_len
            ended_with_match = False
            break

        if i + 2 > n:
            raise LZ4Error("LZ4 truncated match offset")
        off = mv[i] | (mv[i + 1] << 8)
        i += 2
        if off == 0 or off > out_pos:
            raise LZ4Error(f"LZ4 invalid match offset {off} at output pos {out_pos}")
        match_len = (token & 0x0F) + MIN_MATCH
        if (token & 0x0F) == 15:
            extra, i = _read_ext_len(mv, i)
            match_len += extra

        if expected_size >= 13:
            if out_pos > expected_size - MF_LIMIT:
                raise LZ4Error(
                    f"LZ4 match starts within last {MF_LIMIT} bytes "
                    f"(pos={out_pos}, expected={expected_size})"
                )
            if out_pos + match_len > expected_size - LAST_LITERALS:
                raise LZ4Error(
                    f"LZ4 match extends into last {LAST_LITERALS} bytes "
                    f"(end={out_pos + match_len}, expected={expected_size})"
                )

        out_pos += match_len
        if out_pos > expected_size:
            raise LZ4Error(f"LZ4 match exceeded expected size ({out_pos} > {expected_size})")
        ended_with_match = True

    if out_pos != expected_size:
        raise LZ4Error(f"LZ4 decoded size {out_pos} != expected {expected_size}")
    if ended_with_match:
        raise LZ4Error("LZ4 block does not end with a literals-only sequence")
    if expected_size >= 13 and last_lit_len < LAST_LITERALS:
        raise LZ4Error(
            f"LZ4 final literal run too short ({last_lit_len} < {LAST_LITERALS}) "
            f"for {expected_size}-byte block"
        )


def _write_ext_len(out: bytearray, n: int) -> None:
    while n >= 255:
        out.append(255)
        n -= 255
    out.append(n)


def _compress_python(src: bytes) -> bytes:
    """Fast pure-Python greedy LZ4 block compressor honoring end-of-block rules."""
    n = len(src)
    out = bytearray()

    def emit_seq(lit_start: int, lit_end: int, off: int, match_len: int) -> None:
        lit_len = lit_end - lit_start
        ml_code = (match_len - MIN_MATCH) if off > 0 else 0
        token = ((15 if lit_len >= 15 else lit_len) << 4) | (
            (15 if ml_code >= 15 else ml_code) if off > 0 else 0
        )
        out.append(token)
        if lit_len >= 15:
            _write_ext_len(out, lit_len - 15)
        out.extend(src[lit_start:lit_end])
        if off > 0:
            out.append(off & 0xFF)
            out.append((off >> 8) & 0xFF)
            if ml_code >= 15:
                _write_ext_len(out, ml_code - 15)

    if n < 13:
        emit_seq(0, n, 0, 0)
        return bytes(out)

    table = [-1] * _HASH_SIZE
    lit_start = 0
    i = 0
    mf_limit = n - MF_LIMIT
    match_limit = n - LAST_LITERALS
    unpack_u32 = struct.unpack_from

    while i <= mf_limit:
        val = unpack_u32("<I", src, i)[0]
        h = ((val * _PRIME) >> 18) & _HASH_MASK
        cand = table[h]
        table[h] = i
        if cand >= 0 and i - cand <= MAX_DISTANCE and unpack_u32("<I", src, cand)[0] == val:
            m_len = MIN_MATCH
            max_m = match_limit - i
            # Expand in 8-byte chunks first for speed on flat/transparent regions
            while m_len + 8 <= max_m and src[cand + m_len : cand + m_len + 8] == src[i + m_len : i + m_len + 8]:
                m_len += 8
            while m_len < max_m and src[cand + m_len] == src[i + m_len]:
                m_len += 1
            emit_seq(lit_start, i, i - cand, m_len)
            i += m_len
            lit_start = i
            continue
        i += 1

    emit_seq(lit_start, n, 0, 0)
    return bytes(out)


def compress_block(src: bytes | bytearray, prefer_c_ext: bool = True) -> bytes:
    """Compress raw bytes into a firmware-compliant raw LZ4 block.

    Uses `lz4.block` HC level 12 (same as vendor/fwkit) when installed; falls
    back to a fast pure-Python encoder. Always validates end-of-block compliance.
    """
    raw = bytes(src)
    if prefer_c_ext:
        try:
            import lz4.block as lz4_block  # type: ignore[import-not-found]

            compressed = lz4_block.compress(
                raw, store_size=False, mode="high_compression", compression=12
            )
            validate_block(compressed, len(raw))
            return compressed
        except ImportError:
            pass
    compressed = _compress_python(raw)
    validate_block(compressed, len(raw))
    return compressed
