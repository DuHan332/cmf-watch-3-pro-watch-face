"""Unit and round-trip tests for the cmfwf CMF Watch 3 Pro toolchain."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from cmfwf import cli
from cmfwf.lz4_codec import LZ4Error, compress_block, decompress_block, validate_block
from cmfwf.pixels import (
    CF_A4,
    CF_A8,
    CF_BGRA8888,
    CF_RGB565,
    CF_RGB565_A8,
    decode_resource_to_image,
    encode_image_to_resource,
)
from cmfwf.sources import TAG_AOD, TAG_PREVIEW
from cmfwf.validate import validate_bin, validate_face
from cmfwf.wfdl import Resource, build_bin, pack_from_dir, parse_bin, unpack_to_dir

REPO_ROOT = Path(__file__).resolve().parent.parent
GD_BIN = REPO_ROOT / "watchfaces" / "GD" / "GD.bin"
GD_DIR = REPO_ROOT / "watchfaces" / "GD"
BAUHAUS_BIN = REPO_ROOT / "watchfaces" / "Bauhaus" / "Bauhaus.bin"


class TestToolchain(unittest.TestCase):
    def test_gd_bin_byte_identical_round_trip(self) -> None:
        raw = GD_BIN.read_bytes()
        face = parse_bin(raw)
        rebuilt = build_bin(face)
        self.assertEqual(raw, rebuilt, "Untouched parse_bin -> build_bin must be byte-identical")

    def test_gd_bin_validates_for_watch_3_pro(self) -> None:
        report = validate_bin(GD_BIN.read_bytes(), device="watch_3_pro")
        self.assertTrue(report.ok, f"Unexpected errors: {report.errors}")
        self.assertEqual(report.resource_count, 76)
        self.assertEqual(len(report.screen_budgets), 2)

    def test_bauhaus_bin_validates_for_watch_3_pro(self) -> None:
        report = validate_bin(BAUHAUS_BIN.read_bytes(), device="watch_3_pro")
        self.assertTrue(report.ok, f"Unexpected errors: {report.errors}")
        self.assertEqual(len(report.screen_budgets), 2)

    def test_unpack_and_repack_pixel_lossless_round_trip(self) -> None:
        orig_face = parse_bin(GD_BIN.read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            unpacked = tmp_path / "unpacked"
            rebuilt_bin = tmp_path / "rebuilt.bin"

            unpack_to_dir(GD_BIN, unpacked)
            binary = pack_from_dir(unpacked, rebuilt_bin, validate=True, device="watch_3_pro")

            report = validate_bin(binary, device="watch_3_pro")
            self.assertTrue(report.ok, f"Rebuilt .bin failed validation: {report.errors}")

            new_face = parse_bin(binary)
            self.assertEqual(new_face.name, orig_face.name)
            self.assertEqual(new_face.name_raw, orig_face.name_raw)
            self.assertEqual(len(new_face.resources), len(orig_face.resources))

            # Every decoded image must match original pixel-for-pixel
            for i, (r_old, r_new) in enumerate(zip(orig_face.resources, new_face.resources)):
                self.assertEqual((r_old.cf, r_old.w, r_old.h), (r_new.cf, r_new.w, r_new.h))
                img_old = decode_resource_to_image(r_old.cf, r_old.w, r_old.h, r_old.data)
                img_new = decode_resource_to_image(r_new.cf, r_new.w, r_new.h, r_new.data)
                self.assertEqual(
                    img_old.tobytes(),
                    img_new.tobytes(),
                    f"Resource [{i}] pixels changed after PNG unpack -> pack round-trip",
                )

    def test_pack_with_auto_preview_succeeds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_bin = Path(tmp) / "auto.bin"
            binary = pack_from_dir(GD_DIR, out_bin, auto_preview=True, validate=True)
            report = validate_bin(binary, device="watch_3_pro")
            self.assertTrue(report.ok, f"Auto-preview build failed validation: {report.errors}")

    def test_lz4_strict_end_of_block_rules(self) -> None:
        # Short payloads (< 13 bytes)
        for length in (0, 1, 5, 12, 13, 64, 4096):
            payload = (b"ABCD1234" * ((length // 8) + 1))[:length]
            comp = compress_block(payload, prefer_c_ext=False)
            validate_block(comp, length)
            self.assertEqual(decompress_block(comp, length), payload)

        # Synthetic bad block: 20 bytes where a match ends only 2 bytes before EOF (< LAST_LITERALS=5)
        # 8 literals ("AAAAAAAA") + match(off=4, len=10 -> out_pos=18) + 2 trailing literals ("AA")
        bad_short_tail = bytes([0x86]) + b"AAAAAAAA" + bytes([0x04, 0x00]) + bytes([0x20]) + b"AA"
        self.assertEqual(decompress_block(bad_short_tail, 20), b"A" * 20)
        with self.assertRaises(LZ4Error):
            validate_block(bad_short_tail, 20)

        # Synthetic bad block: ends with match (no trailing literals)
        bad_end_match = bytes([0x40]) + b"ABCD" + bytes([0x04, 0x00])
        with self.assertRaises(LZ4Error):
            validate_block(bad_end_match, 8)

    def test_pixel_codecs_round_trip(self) -> None:
        img = Image.new("RGBA", (17, 13))
        for y in range(13):
            for x in range(17):
                img.putpixel((x, y), ((x * 15) & 0xF8, (y * 19) & 0xFC, ((x + y) * 7) & 0xF8, (x * 15) & 0xF0))

        for cf in (CF_RGB565, CF_RGB565_A8, CF_A4, CF_A8, CF_BGRA8888):
            w, h, data = encode_image_to_resource(img, cf, prefer_c_lz4=False)
            decoded = decode_resource_to_image(cf, w, h, data)
            self.assertEqual(decoded.size, (17, 13))
            if cf == CF_BGRA8888:
                self.assertEqual(decoded.tobytes(), img.tobytes())

    def test_validator_rejects_unsafe_watch_3_pro_faces(self) -> None:
        base_face = parse_bin(GD_BIN.read_bytes())

        # 1. Missing AOD preview thumbnail -> must error
        no_aod_prev = copy.deepcopy(base_face)
        for s in no_aod_prev.screens:
            if s["tag"] == TAG_AOD:
                s["subs"] = [sub for sub in s["subs"] if sub["tag"] != TAG_PREVIEW]
        rep = validate_face(no_aod_prev, device="watch_3_pro")
        self.assertFalse(rep.ok)
        self.assertTrue(any("AOD" in e for e in rep.errors))

        # 2. Oversized image (> 480 px) -> must error
        oversize = copy.deepcopy(base_face)
        oversize.resources[1] = Resource(cf=CF_RGB565, w=500, h=500, data=compress_block(b"\x00" * (500 * 500 * 2)))
        rep2 = validate_face(oversize, device="watch_3_pro")
        self.assertFalse(rep2.ok)
        self.assertTrue(any("500x500" in e for e in rep2.errors))

        # 3. Corrupted CRC -> must error
        corrupted = bytearray(GD_BIN.read_bytes())
        corrupted[100] ^= 0xFF
        rep3 = validate_bin(bytes(corrupted), device="watch_3_pro")
        self.assertFalse(rep3.ok)

        # 4. Watch 3 Pro RAM budget exceeded (> 5.0 MB on one screen) -> must error
        heavy = copy.deepcopy(base_face)
        # Add 8 extra 466x466 RGB565+A8 layers (~651 KB each -> ~5.9 MB total)
        bg_data = heavy.resources[1].data
        main_screen = heavy.screens[0]
        for _ in range(8):
            idx = len(heavy.resources)
            heavy.resources.append(Resource(cf=CF_RGB565_A8, w=466, h=466, data=bg_data))
            main_screen["subs"].append(
                {
                    "tag": 0x30,
                    "subs": [
                        {
                            "tag": 0x01,
                            "x": 0,
                            "y": 0,
                            "meta": "00" * 14,
                            "refType": 0x61,
                            "images": [idx],
                        }
                    ],
                }
            )
        rep4 = validate_face(heavy, device="watch_3_pro")
        self.assertFalse(rep4.ok)
        self.assertTrue(any("RAM" in e for e in rep4.errors))

    def test_cli_new_pack_verify_preview_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "MyDial"
            out_bin = Path(tmp) / "MyDial.bin"
            prev_dir = Path(tmp) / "previews"

            self.assertEqual(cli.main(["new", "MyDial", "--template", str(GD_DIR), "--out", str(proj)]), 0)
            self.assertEqual(cli.main(["pack", str(proj), str(out_bin), "--auto-preview"]), 0)
            self.assertEqual(cli.main(["verify", str(out_bin)]), 0)
            self.assertEqual(cli.main(["preview", str(out_bin), "-o", str(prev_dir), "--circle"]), 0)

            self.assertTrue((prev_dir / "normal.png").is_file())
            self.assertTrue((prev_dir / "aod.png").is_file())
            parsed = parse_bin(out_bin.read_bytes())
            self.assertEqual(parsed.name, "MyDial")


if __name__ == "__main__":
    unittest.main()
