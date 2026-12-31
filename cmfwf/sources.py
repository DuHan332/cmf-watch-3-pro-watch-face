"""CMF WFDL TLV tag names, data source IDs, and preview simulation values."""

from __future__ import annotations

from dataclasses import dataclass

# TLV tags (matches FMC Tools `src/lib/modules/editor/core/format/raw.ts`)
TAG_STRUCT = 0x01
TAG_BIND = 0x02
TAG_PIVOT = 0x05
TAG_PV_STRUCT = 0x08
TAG_ROOT = 0x20
TAG_MAIN = 0x21
TAG_AOD = 0x22
TAG_PREVIEW = 0x28
TAG_IMAGE = 0x30
TAG_FMT = 0x40
TAG_FRAME = 0x48
TAG_ARC = 0x5A
TAG_ARC_CLIPPED = 0x5B
TAG_PROC = 0x5C
TAG_BODY83 = 0x5D
TAG_BODY84 = 0x5E
TAG_SLOT = 0x5F
TAG_NUMBER = 0x60
TAG_BODY89 = 0x63
TAG_GROUP = 0x68
TAG_HAND = 0x70
TAG_RING_PROC = 0x80
TAG_RING_IMG = 0x81
TAG_NAME = 0x86

TAG_NAMES: dict[int, str] = {
    TAG_STRUCT: "struct",
    TAG_BIND: "bind",
    TAG_PIVOT: "pivot",
    TAG_PV_STRUCT: "preview_struct",
    TAG_ROOT: "root",
    TAG_MAIN: "main_screen",
    TAG_AOD: "aod_screen",
    TAG_PREVIEW: "preview",
    TAG_IMAGE: "image",
    TAG_FMT: "fmt",
    TAG_FRAME: "frame",
    TAG_ARC: "arc",
    TAG_ARC_CLIPPED: "arc_clipped",
    TAG_PROC: "proc",
    TAG_BODY83: "body83",
    TAG_BODY84: "body84",
    TAG_SLOT: "slot",
    TAG_NUMBER: "number",
    TAG_BODY89: "body89",
    TAG_GROUP: "group",
    TAG_HAND: "hand",
    TAG_RING_PROC: "ring_proc",
    TAG_RING_IMG: "ring_img",
    TAG_NAME: "name",
}

# Fixed-layout leaf tags that speculative TLV descent must not split
LEAF_TAGS: frozenset[int] = frozenset(
    {
        TAG_BIND,
        TAG_FMT,
        TAG_FRAME,
        TAG_ARC,
        TAG_ARC_CLIPPED,
        TAG_SLOT,
        TAG_PROC,
        TAG_BODY83,
        TAG_BODY84,
        TAG_BODY89,
    }
)

CONTAINER_TAGS: frozenset[int] = frozenset(
    {
        TAG_MAIN,
        TAG_AOD,
        TAG_IMAGE,
        0x38,
        TAG_NUMBER,
        TAG_GROUP,
        TAG_HAND,
        0x80,
        0x81,
        0x82,
        0x83,
        0x84,
        0x85,
        0x89,
    }
)

# Live data source IDs (meta[9], verified from FMC Tools `docs/cmf-protocol.md`)
DATA_SOURCE_NAMES: dict[int, str] = {
    0x00: "static",
    0x01: "hour",
    0x02: "hour_tens_12h",
    0x03: "hour_ones_12h",
    0x04: "hour_24h",
    0x07: "hour_24h",
    0x0A: "hand_hour",
    0x0B: "minute",
    0x0E: "hand_minute",
    0x0F: "second_smooth",
    0x12: "hand_second",
    0x15: "year",
    0x16: "month",
    0x17: "day",
    0x18: "weekday",
    0x19: "steps",
    0x1A: "heart_rate",
    0x1C: "calories",
    0x1E: "calories",
    0x22: "distance_km",
    0x23: "distance_mi",
    0x24: "battery",
    0x30: "battery",
    0x48: "stand_hours",
    0x6A: "exercise_min",
    0x6B: "exercise_goal",
    0x6C: "exercise_pct",
    0x70: "hand_hour",
    0x71: "hand_minute",
    0x72: "hand_second",
    0x74: "distance_km_frac",
    0x75: "distance_mi_frac",
}

HAND_KINDS: dict[int, str] = {
    0x0A: "hour",
    0x0E: "minute",
    0x12: "second",
    0x70: "hour",
    0x71: "minute",
    0x72: "second",
}


@dataclass
class SimState:
    """Simulated watch state for rendering live previews."""

    hour: int = 10
    minute: int = 9
    second: float = 36.0
    year: int = 2026
    month: int = 12
    day: int = 8
    weekday: int = 4  # 0=Sun, 1=Mon, ..., 4=Thu, ..., 6=Sat
    battery: int = 80
    steps: int = 6420
    heart_rate: int = 72
    calories: int = 340
    distance_km: float = 4.8
    stand_hours: int = 8
    exercise_min: int = 25

    def value_for(self, source_id: int) -> float:
        """Evaluate a CMF data source ID to its numeric value."""
        h12 = self.hour % 12 or 12
        if source_id in (0x01, 0x04, 0x07):
            return float(self.hour)
        if source_id == 0x02:
            return float(h12 // 10)
        if source_id == 0x03:
            return float(h12 % 10)
        if source_id in (0x0A, 0x70):
            # Scaled to 0..60 (matches max=60 on watch hand structs)
            return ((self.hour % 12) + self.minute / 60.0) * 5.0
        if source_id == 0x0B:
            return float(self.minute)
        if source_id in (0x0E, 0x71):
            return self.minute + self.second / 60.0
        if source_id in (0x0F, 0x12, 0x72):
            return float(self.second)
        if source_id == 0x15:
            return float(self.year)
        if source_id == 0x16:
            return float(self.month)
        if source_id == 0x17:
            return float(self.day)
        if source_id == 0x18:
            return float(self.weekday % 7)
        if source_id == 0x19:
            return float(self.steps)
        if source_id == 0x1A:
            return float(self.heart_rate)
        if source_id in (0x1C, 0x1E):
            return float(self.calories)
        if source_id == 0x22:
            return float(int(self.distance_km))
        if source_id == 0x23:
            return float(int(self.distance_km * 0.621371))
        if source_id in (0x24, 0x30):
            return float(self.battery)
        if source_id == 0x48:
            return float(self.stand_hours)
        if source_id == 0x6A:
            return float(self.exercise_min)
        if source_id == 0x6B:
            return 30.0
        if source_id == 0x6C:
            return min(100.0, self.exercise_min * 100.0 / 30.0)
        if source_id == 0x74:
            return float(int(round((self.distance_km % 1.0) * 100)))
        if source_id == 0x75:
            mi = self.distance_km * 0.621371
            return float(int(round((mi % 1.0) * 100)))
        return 0.0
