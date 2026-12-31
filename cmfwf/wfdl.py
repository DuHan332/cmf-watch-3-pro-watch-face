"""WFDL / FMC `.bin` watch face parser, compiler, unpacker, and packer.

Binary layout (verified byte-for-byte against `fmctools/fmc` and `fwkit`):
  - `0x00..0x23` (36 B) : Header
      +0x00 u32  raw_crc32(header[4:36] + tree_section)
      +0x04 u32  version (1)
      +0x08 16B  nameRaw (15B NUL-padded name + byte +0x17 tail, e.g. 0x0a)
      +0x18 u32  footer_offset = total_size - 36
      +0x1C u32  resources_length
      +0x20 u32  raw_crc32(resources_section)
  - `0x24..`     (3 + L): Tree section `[0x20][L u16 LE][screen TLVs...]`
  - `...`        (R B)  : Resources `[u32 hdr][u32 size][payload]...`
      hdr = (cf & 0x1F) | ((w & 0x7FF) << 10) | ((h & 0x7FF) << 21)
  - `end-36..`   (36 B) : Footer = byte-identical copy of header[0:36]
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image

from .crc32 import raw_crc32
from .pixels import (
    CF_ETC2_RGBA8,
    CF_JPEG,
    CF_NAMES,
    decode_resource_to_image,
    encode_image_to_resource,
)
from .sources import (
    DATA_SOURCE_NAMES,
    HAND_KINDS,
    LEAF_TAGS,
    TAG_AOD,
    TAG_HAND,
    TAG_IMAGE,
    TAG_MAIN,
    TAG_NAME,
    TAG_NUMBER,
    TAG_PIVOT,
    TAG_PREVIEW,
    TAG_PV_STRUCT,
    TAG_ROOT,
    TAG_STRUCT,
)

HDR_SIZE = 36


@dataclass
class Resource:
    """Single texture resource stored inside a WFDL `.bin` package."""

    cf: int
    w: int
    h: int
    data: bytes
    extra: int = 0  # bits 5..9 of resource header (normally 0)

    def header_u32(self) -> int:
        return (
            (self.cf & 0x1F)
            | ((self.extra & 0x1F) << 5)
            | ((self.w & 0x7FF) << 10)
            | ((self.h & 0x7FF) << 21)
        )


@dataclass
class Face:
    """In-memory representation matching FMC Tools `face.json` schema."""

    name: str
    screens: list[dict[str, Any]]
    resources: list[Resource]
    name_raw: str | None = None  # 16-byte hex string (preserves byte +0x17)
    version: int = 1
    untitled: bool = False


@dataclass
class _TLVNode:
    tag: int
    raw: bytes
    children: list[_TLVNode] | None = None


def _i16(b: bytes, off: int) -> int:
    return struct.unpack_from("<h", b, off)[0]


def _u16(b: bytes, off: int) -> int:
    return struct.unpack_from("<H", b, off)[0]


def _u32(b: bytes, off: int) -> int:
    return struct.unpack_from("<I", b, off)[0]


def _all_zero(b: bytes) -> bool:
    return all(c == 0 for c in b)


def _parse_tlv(data: bytes, depth: int = 0) -> list[_TLVNode] | None:
    nodes: list[_TLVNode] = []
    off = 0
    n = len(data)
    while off < n:
        if off + 3 > n:
            return None
        tag = data[off]
        ln = _u16(data, off + 1)
        if off + 3 + ln > n:
            return None
        val = data[off + 3 : off + 3 + ln]
        children = None
        if ln >= 3 and depth < 12 and tag not in LEAF_TAGS:
            children = _parse_tlv(val, depth + 1)
        nodes.append(_TLVNode(tag=tag, raw=val, children=children))
        off += 3 + ln
    return nodes


def _parse_ref_tail(
    val: bytes,
    off: int,
    resources: list[Resource],
    res_offset_map: dict[int, int],
) -> tuple[int, list[int]] | None:
    if off + 3 > len(val):
        return None
    ref_type = val[off]
    count = _u16(val, off + 1)
    p = off + 3
    if p + 4 > len(val):
        return None
    first_off = _u32(val, p)
    p += 4
    if first_off not in res_offset_map:
        return None

    if ref_type == 0x01:
        if count == 0 or p + 4 * (count - 1) != len(val):
            return None
        images = [res_offset_map[first_off]]
        for k in range(1, count):
            o = _u32(val, p + 4 * (k - 1))
            if o not in res_offset_map:
                return None
            images.append(res_offset_map[o])
        return ref_type, images

    if ref_type in (0x61, 0x71):
        if count == 0 or p + 2 * count != len(val):
            return None
        images = []
        cur = first_off
        for k in range(count):
            if cur not in res_offset_map:
                return None
            idx = res_offset_map[cur]
            images.append(idx)
            if k < count - 1:
                blk = len(resources[idx].data) + 8
                if blk != _u16(val, p + 2 * k):
                    return None
                cur += blk
        return ref_type, images

    return None


def _node_to_dict(
    node: _TLVNode,
    resources: list[Resource],
    res_offset_map: dict[int, int],
    parent_tag: int,
) -> dict[str, Any]:
    j: dict[str, Any] = {"tag": node.tag}
    v = node.raw

    if node.tag == TAG_NAME and len(v) == 64:
        end = v.find(0)
        if end != -1 and _all_zero(v[end:]):
            j["text"] = v[:end].decode("utf-8", errors="replace")
            return j

    if node.tag == TAG_STRUCT and len(v) >= 18:
        j["x"] = _i16(v, 0)
        j["y"] = _i16(v, 2)
        j["meta"] = v[4:18].hex()
        if len(v) > 18:
            ref = _parse_ref_tail(v, 18, resources, res_offset_map)
            if ref is not None:
                j["refType"], j["images"] = ref
            else:
                j["tail"] = v[18:].hex()
        return j

    if node.tag == TAG_PV_STRUCT and len(v) >= 5:
        ref = _parse_ref_tail(v, 5, resources, res_offset_map)
        if ref is not None:
            j["prefix"] = v[:5].hex()
            j["refType"], j["images"] = ref
            return j

    if node.tag == TAG_PIVOT and len(v) == 5 and parent_tag == TAG_HAND:
        j["flag"] = v[0]
        j["pivotX"] = _i16(v, 1)
        j["pivotY"] = _i16(v, 3)
        return j

    if node.children is not None and node.tag not in LEAF_TAGS:
        j["subs"] = [_node_to_dict(c, resources, res_offset_map, node.tag) for c in node.children]
        return j

    j["hex"] = v.hex()
    return j


def parse_bin(data: bytes | bytearray) -> Face:
    """Parse a WFDL / FMC `.bin` watch face binary into a `Face` object."""
    raw = bytes(data)
    if len(raw) < HDR_SIZE * 2 + 3:
        raise ValueError(f"File too short to be a WFDL package ({len(raw)} bytes)")

    hdr = raw[:HDR_SIZE]
    ftr = raw[-HDR_SIZE:]
    if hdr != ftr:
        raise ValueError("Header and 36-byte footer do not match")

    hdr_crc, version, name_bytes, footer_off, res_len, res_crc = struct.unpack("<II16sIII", hdr)
    if footer_off != len(raw) - HDR_SIZE:
        raise ValueError(f"Header footer_offset {footer_off} != actual {len(raw) - HDR_SIZE}")

    if raw[HDR_SIZE] != TAG_ROOT:
        raise ValueError(f"Expected root tag 0x20 at 0x24, got 0x{raw[HDR_SIZE]:02x}")

    tree_len = _u16(raw, HDR_SIZE + 1)
    tree_start = HDR_SIZE + 3
    tree_end = tree_start + tree_len
    if tree_end + res_len != len(raw) - HDR_SIZE:
        raise ValueError(
            f"Section size mismatch: tree_end({tree_end}) + res_len({res_len}) != {len(raw) - HDR_SIZE}"
        )

    calc_hdr_crc = raw_crc32(raw[4:tree_end])
    if calc_hdr_crc != hdr_crc:
        raise ValueError(f"Header/tree CRC32 mismatch: file=0x{hdr_crc:08x}, calc=0x{calc_hdr_crc:08x}")

    res_section = raw[tree_end : tree_end + res_len]
    calc_res_crc = raw_crc32(res_section)
    if calc_res_crc != res_crc:
        raise ValueError(f"Resources CRC32 mismatch: file=0x{res_crc:08x}, calc=0x{calc_res_crc:08x}")

    resources: list[Resource] = []
    res_offset_map: dict[int, int] = {}
    pos = tree_end
    res_end = tree_end + res_len
    while pos < res_end:
        if pos + 8 > res_end:
            raise ValueError(f"Truncated resource header at 0x{pos:x}")
        rhdr, rsz = struct.unpack_from("<II", raw, pos)
        if pos + 8 + rsz > res_end:
            raise ValueError(f"Truncated resource payload at 0x{pos:x} (size={rsz})")
        res_offset_map[pos] = len(resources)
        resources.append(
            Resource(
                cf=rhdr & 0x1F,
                extra=(rhdr >> 5) & 0x1F,
                w=(rhdr >> 10) & 0x7FF,
                h=(rhdr >> 21) & 0x7FF,
                data=raw[pos + 8 : pos + 8 + rsz],
            )
        )
        pos += 8 + rsz

    tlv_nodes = _parse_tlv(raw[tree_start:tree_end], 0)
    if tlv_nodes is None:
        raise ValueError("Failed to parse root TLV tree")

    screens = [_node_to_dict(n, resources, res_offset_map, TAG_ROOT) for n in tlv_nodes]

    # Resolve name from 0x86 node or header name_bytes
    nul = name_bytes.find(0)
    hdr_name = (name_bytes[:nul] if nul != -1 else name_bytes[:15]).decode("utf-8", errors="replace")
    untitled = not any(
        any(sub.get("tag") == TAG_NAME for sub in s.get("subs", [])) for s in screens
    )
    display_name = hdr_name
    for s in screens:
        for sub in s.get("subs", []):
            if sub.get("tag") == TAG_NAME and "text" in sub:
                display_name = sub["text"]
                break

    return Face(
        name=display_name,
        name_raw=name_bytes.hex(),
        version=version,
        untitled=untitled,
        screens=screens,
        resources=resources,
    )


def _ref_tail_bytes(
    node: dict[str, Any],
    resources: list[Resource],
    offsets: list[int],
) -> bytes:
    images: list[int] = node["images"]
    if not images:
        raise ValueError(f"tag 0x{node['tag']:02x}: empty images list")

    ref_type: int = node["refType"]
    for idx in images:
        if idx < 0 or idx >= len(resources):
            raise ValueError(f"tag 0x{node['tag']:02x}: resource index {idx} out of range")

    # For multi-frame 0x61/0x71 refs, verify frames are consecutive and non-last blocks fit u16;
    # upgrade cleanly to 0x01 absolute offset table if a non-last block exceeds 65535 bytes.
    if ref_type in (0x61, 0x71):
        for k in range(1, len(images)):
            if images[k] != images[k - 1] + 1:
                raise ValueError(
                    f"tag 0x{node['tag']:02x}: refType 0x{ref_type:02x} requires consecutive "
                    f"resource indices, got {images}"
                )
        if len(images) > 1 and any(len(resources[idx].data) + 8 > 0xFFFF for idx in images[:-1]):
            ref_type = 0x01

    out = bytearray()
    out.extend(struct.pack("<BHI", ref_type, len(images), offsets[images[0]]))
    if ref_type == 0x01:
        for idx in images[1:]:
            out.extend(struct.pack("<I", offsets[idx]))
        return bytes(out)

    if ref_type not in (0x61, 0x71):
        raise ValueError(f"tag 0x{node['tag']:02x}: unknown refType 0x{ref_type:02x}")

    for idx in images:
        blk = (len(resources[idx].data) + 8) & 0xFFFF
        out.extend(struct.pack("<H", blk))
    return bytes(out)


def _node_to_bytes(node: dict[str, Any], resources: list[Resource], offsets: list[int]) -> bytes:
    tag = node["tag"]
    if "text" in node:
        raw_text = node["text"].encode("utf-8")[:63]
        val = raw_text + b"\x00" * (64 - len(raw_text))
    elif "images" in node:
        parts: list[bytes] = []
        if "x" in node:
            meta = bytes.fromhex(node["meta"])
            if len(meta) != 14:
                raise ValueError(f"tag 0x{tag:02x}: meta must be 14 bytes, got {len(meta)}")
            parts.append(struct.pack("<hh", int(node["x"]), int(node["y"])))
            parts.append(meta)
        else:
            prefix = bytes.fromhex(node["prefix"])
            if len(prefix) != 5:
                raise ValueError(f"tag 0x{tag:02x}: prefix must be 5 bytes, got {len(prefix)}")
            parts.append(prefix)
        parts.append(_ref_tail_bytes(node, resources, offsets))
        val = b"".join(parts)
    elif "x" in node and tag == TAG_STRUCT:
        meta = bytes.fromhex(node["meta"])
        if len(meta) != 14:
            raise ValueError(f"tag 0x{tag:02x}: meta must be 14 bytes, got {len(meta)}")
        tail = bytes.fromhex(node.get("tail", ""))
        val = struct.pack("<hh", int(node["x"]), int(node["y"])) + meta + tail
    elif "pivotX" in node:
        val = struct.pack("<Bhh", int(node.get("flag", 0)), int(node["pivotX"]), int(node["pivotY"]))
    elif "subs" in node:
        val = b"".join(_node_to_bytes(sub, resources, offsets) for sub in node["subs"])
    else:
        val = bytes.fromhex(node.get("hex", ""))

    if len(val) > 0xFFFF:
        raise ValueError(f"TLV node 0x{tag:02x} exceeds 65535 bytes ({len(val)})")
    return struct.pack("<BH", tag, len(val)) + val


def build_bin(face: Face) -> bytes:
    """Compile a `Face` object into a complete WFDL `.bin` package.

    Automatically computes exact resource offsets, block sizes, header/tree
    CRC32, resources CRC32, and appends the byte-identical 36-byte footer.
    """
    resources = face.resources
    offsets = [0] * len(resources)

    # Pass 1: measure tree byte length (depends on refTail lengths, not offset values)
    tree_body = b"".join(_node_to_bytes(s, resources, offsets) for s in face.screens)
    off = HDR_SIZE + 3 + len(tree_body)
    for i, r in enumerate(resources):
        offsets[i] = off
        off += 8 + len(r.data)

    # Pass 2: emit tree with exact absolute offsets
    tree_body = b"".join(_node_to_bytes(s, resources, offsets) for s in face.screens)
    if len(tree_body) > 0xFFFF:
        raise ValueError(f"TLV tree exceeds 65535 bytes ({len(tree_body)})")
    tree_section = struct.pack("<BH", TAG_ROOT, len(tree_body)) + tree_body

    res_parts = []
    for r in resources:
        res_parts.append(struct.pack("<II", r.header_u32(), len(r.data)))
        res_parts.append(r.data)
    res_section = b"".join(res_parts)

    total_size = HDR_SIZE + len(tree_section) + len(res_section) + HDR_SIZE

    name_field = bytearray(16)
    if face.name_raw:
        raw_nb = bytes.fromhex(face.name_raw)[:16]
        name_field[: len(raw_nb)] = raw_nb
    else:
        enc = face.name.encode("utf-8")[:15]
        name_field[: len(enc)] = enc
        name_field[15] = 0x0A  # preserve standard tail byte seen on GD.bin

    hdr_tail = struct.pack(
        "<I16sIII",
        face.version,
        bytes(name_field),
        total_size - HDR_SIZE,
        len(res_section),
        raw_crc32(res_section),
    )
    hdr_crc = raw_crc32(hdr_tail + tree_section)
    hdr = struct.pack("<I", hdr_crc) + hdr_tail
    return hdr + tree_section + res_section + hdr


def _infer_resource_labels(screens: list[dict[str, Any]], count: int) -> dict[int, str]:
    """Infer readable asset filenames (e.g. `main_bg`, `aod_hand_hour`) from the TLV tree."""
    labels: dict[int, str] = {}
    used_names: dict[str, int] = {}

    def unique(base: str) -> str:
        n = used_names.get(base, 0)
        used_names[base] = n + 1
        return base if n == 0 else f"{base}_{n + 1}"

    def walk(node: dict[str, Any], prefix: str, parent_tag: int) -> None:
        tag = node.get("tag")
        if tag == TAG_PREVIEW:
            for sub in node.get("subs", []):
                imgs = sub.get("images") or []
                for k, idx in enumerate(imgs):
                    if idx not in labels:
                        labels[idx] = unique(f"{prefix}_preview") if len(imgs) == 1 else unique(f"{prefix}_preview_{k}")
            return

        if "images" in node and node["images"]:
            imgs = node["images"]
            meta_hex = node.get("meta")
            src_id = int(meta_hex[18:20], 16) if meta_hex and len(meta_hex) == 28 else 0
            if parent_tag == TAG_HAND:
                role = f"hand_{HAND_KINDS.get(src_id, f'0x{src_id:02x}')}"
            elif parent_tag == TAG_NUMBER:
                role = DATA_SOURCE_NAMES.get(src_id, f"num_0x{src_id:02x}")
            elif parent_tag == TAG_IMAGE:
                role = "bg" if (node.get("x") == 0 and node.get("y") == 0 and src_id == 0) else DATA_SOURCE_NAMES.get(src_id, "img")
            else:
                role = DATA_SOURCE_NAMES.get(src_id, f"tag{parent_tag:02x}")

            base = unique(f"{prefix}_{role}")
            for k, idx in enumerate(imgs):
                if idx not in labels:
                    labels[idx] = base if len(imgs) == 1 else f"{base}_{k}"
            return

        for sub in node.get("subs", []):
            walk(sub, prefix, tag)

    for s in screens:
        stag = s.get("tag")
        sprefix = "main" if stag == TAG_MAIN else ("aod" if stag == TAG_AOD else f"s{stag:02x}")
        walk(s, sprefix, stag)

    for i in range(count):
        labels.setdefault(i, f"res_{i:03d}")
    return labels


def unpack_to_dir(
    bin_path: str | Path,
    out_dir: str | Path,
    *,
    keep_raw: bool = False,
) -> Face:
    """Unpack a `.bin` watch face into `face.json` + editable PNG assets."""
    src = Path(bin_path)
    out = Path(out_dir)
    assets_dir = out / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = out / "raw"
    if keep_raw:
        raw_dir.mkdir(parents=True, exist_ok=True)

    face = parse_bin(src.read_bytes())
    labels = _infer_resource_labels(face.screens, len(face.resources))

    res_manifest: list[dict[str, Any]] = []
    for idx, r in enumerate(face.resources):
        stem = f"{idx:03d}_{labels[idx]}"
        entry: dict[str, Any] = {
            "index": idx,
            "cf": r.cf,
            "cfName": CF_NAMES.get(r.cf, f"cf_{r.cf}"),
            "w": r.w,
            "h": r.h,
        }
        if r.extra:
            entry["extra"] = r.extra

        if r.cf == CF_JPEG:
            rel = f"assets/{stem}.jpg"
            (out / rel).write_bytes(r.data)
            entry["file"] = rel
        elif r.cf == CF_ETC2_RGBA8:
            rel = f"assets/{stem}.etc2.lz4"
            (out / rel).write_bytes(r.data)
            entry["rawFile"] = rel
        else:
            rel = f"assets/{stem}.png"
            img = decode_resource_to_image(r.cf, r.w, r.h, r.data)
            img.save(out / rel, format="PNG")
            entry["file"] = rel

        if keep_raw:
            raw_rel = f"raw/{idx:03d}.bin"
            (out / raw_rel).write_bytes(r.data)
            entry["rawFile"] = raw_rel

        res_manifest.append(entry)

    face_doc: dict[str, Any] = {
        "schema": "cmfwf/v1 (FMC-compatible)",
        "name": face.name,
        "nameRaw": face.name_raw,
        "version": face.version,
    }
    if face.untitled:
        face_doc["untitled"] = True
    face_doc["screens"] = face.screens
    face_doc["resources"] = res_manifest

    (out / "face.json").write_text(
        json.dumps(face_doc, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return face


def load_face_from_dir(project_dir: str | Path, *, prefer_c_lz4: bool = True) -> Face:
    """Load an unpacked `face.json` + PNG assets directory into a `Face`."""
    root = Path(project_dir)
    doc = json.loads((root / "face.json").read_text(encoding="utf-8"))

    resources: list[Resource] = []
    for item in doc["resources"]:
        cf = int(item["cf"])
        extra = int(item.get("extra", 0))
        if "file" in item:
            img_path = root / item["file"]
            if cf == CF_JPEG and img_path.suffix.lower() in (".jpg", ".jpeg"):
                raw_jpg = img_path.read_bytes()
                with Image.open(img_path) as im:
                    w, h = im.size
                resources.append(Resource(cf=cf, w=w, h=h, data=raw_jpg, extra=extra))
            else:
                with Image.open(img_path) as im:
                    w, h, payload = encode_image_to_resource(im, cf, prefer_c_lz4=prefer_c_lz4)
                resources.append(Resource(cf=cf, w=w, h=h, data=payload, extra=extra))
        elif "rawFile" in item:
            raw_bytes = (root / item["rawFile"]).read_bytes()
            resources.append(
                Resource(
                    cf=cf,
                    w=int(item["w"]),
                    h=int(item["h"]),
                    data=raw_bytes,
                    extra=extra,
                )
            )
        else:
            raise ValueError(f"Resource {item.get('index')} has neither 'file' nor 'rawFile'")

    name = str(doc.get("name", "WatchFace"))
    name_raw = doc.get("nameRaw")
    # Sync header name bytes if user edited `name` without manually updating `nameRaw`
    if name_raw:
        raw_nb = bytearray(bytes.fromhex(name_raw)[:16].ljust(16, b"\x00"))
        nul = raw_nb.find(0)
        raw_name_str = (raw_nb[:nul] if nul != -1 else raw_nb[:15]).decode("utf-8", errors="replace")
        if raw_name_str != name:
            tail_byte = raw_nb[15]
            new_nb = bytearray(16)
            enc = name.encode("utf-8")[:15]
            new_nb[: len(enc)] = enc
            new_nb[15] = tail_byte
            name_raw = bytes(new_nb).hex()

    return Face(
        name=name,
        name_raw=name_raw,
        version=int(doc.get("version", 1)),
        untitled=bool(doc.get("untitled", False)),
        screens=doc["screens"],
        resources=resources,
    )


def pack_from_dir(
    project_dir: str | Path,
    out_bin: str | Path,
    *,
    auto_preview: bool = False,
    validate: bool = True,
    device: str = "watch_3_pro",
    allow_oversize: bool = False,
    prefer_c_lz4: bool = True,
) -> bytes:
    """Pack an unpacked watch face directory into a validated `.bin` file."""
    from .preview import update_face_previews
    from .validate import validate_bin

    face = load_face_from_dir(project_dir, prefer_c_lz4=prefer_c_lz4)
    if auto_preview:
        update_face_previews(face, prefer_c_lz4=prefer_c_lz4)

    binary = build_bin(face)

    if validate:
        report = validate_bin(binary, device=device, allow_oversize=allow_oversize)
        if not report.ok:
            msg = "\n".join(f"  - {e}" for e in report.errors)
            raise ValueError(f"Watch face failed {device} safety validation:\n{msg}")

    out_path = Path(out_bin)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(binary)
    return binary
