"""IEEE reflected raw CRC32 used by CMF WFDL watch face packages.

Matches FMC Tools `rawCRC32` and `fwkit`: polynomial 0xEDB88320, initial
value 0x00000000, and NO final XOR inversion.
"""

from __future__ import annotations


def _make_table() -> tuple[int, ...]:
    table = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (0xEDB88320 ^ (c >> 1)) if (c & 1) else (c >> 1)
        table.append(c & 0xFFFFFFFF)
    return tuple(table)


_CRC32_TABLE = _make_table()


def raw_crc32(data: bytes | bytearray | memoryview) -> int:
    """Compute raw IEEE CRC32 (init=0, no final XOR)."""
    table = _CRC32_TABLE
    crc = 0
    for b in data:
        crc = table[(crc ^ b) & 0xFF] ^ (crc >> 8)
    return crc & 0xFFFFFFFF
