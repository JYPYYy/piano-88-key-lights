"""Versioned host-only MIDI preview contract; no application identity or I/O."""
from dataclasses import dataclass
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "midi-preview-v1"
PAIRING_POLICY = "track-channel-pitch-fifo-source-order-v1"


class MidiImportError(ValueError):
    def __init__(self, code: str, *, track: Optional[int] = None,
                 event: Optional[int] = None):
        self.code, self.track, self.event = code, track, event
        super().__init__(code)


@dataclass(frozen=True)
class Limits:
    max_bytes: int = 2 * 1024 * 1024
    max_tracks: int = 64
    max_events: int = 100_000
    max_notes: int = 20_000
    max_duration_us: int = 600_000_000
    max_canonical_bytes: int = 8 * 1024 * 1024
    max_tick: int = 2_147_483_647

    def __post_init__(self):
        if any(type(v) is not int or v <= 0 for v in vars(self).values()):
            raise ValueError("limits must be positive integers")


@dataclass(frozen=True)
class DecodedEvent:
    """Absolute tick; sequence includes ALL source events, including ignored ones.

    Producers must preserve increasing sequence and nondecreasing tick per track.
    This internal seam is not a claim that an arbitrary decoder is safe to run.
    """
    track: int
    sequence: int
    tick: int
    kind: str
    channel: int = 0
    pitch: int = 0
    velocity: int = 0
    value: int = 0
    numerator: int = 4
    denominator: int = 4
    key: int = 0
    minor: bool = False


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Note(StrictModel):
    note_id: str
    start_tick: int = Field(ge=0)
    duration_tick: int = Field(gt=0)
    pitch: int = Field(ge=0, le=127)
    velocity: int = Field(ge=1, le=127)
    release_velocity: int = Field(ge=0, le=127)
    track_id: int = Field(ge=0)
    channel: int = Field(ge=0, le=15)
    hand: Literal["unknown"] = "unknown"


class TempoPoint(StrictModel):
    tick: int = Field(ge=0)
    microseconds_per_quarter: int = Field(gt=0, le=0xffffff)
    source: Literal["file", "default"]


class MeterPoint(StrictModel):
    tick: int = Field(ge=0)
    numerator: int = Field(ge=1, le=255)
    denominator: int = Field(gt=0)
    source: Literal["file", "default"]


class KeyPoint(StrictModel):
    tick: int = Field(ge=0)
    sharps_flats: int = Field(ge=-7, le=7)
    minor: bool


class PedalEvent(StrictModel):
    tick: int = Field(ge=0)
    track_id: int = Field(ge=0)
    sequence: int = Field(ge=0)
    channel: int = Field(ge=0, le=15)
    value: int = Field(ge=0, le=127)


class WarningCount(StrictModel):
    code: str
    count: int = Field(gt=0)


class Timeline(StrictModel):
    ppq: int = Field(gt=0, le=32767)
    total_ticks: int = Field(ge=0)
    duration_us: int = Field(ge=0)
    tempo_map: tuple[TempoPoint, ...]
    meter_map: tuple[MeterPoint, ...]
    key_signature_map: tuple[KeyPoint, ...]


class Preview(StrictModel):
    schema_version: Literal["midi-preview-v1"] = SCHEMA_VERSION
    pairing_policy: Literal["track-channel-pitch-fifo-source-order-v1"] = PAIRING_POLICY
    status: Literal["review_required"] = "review_required"
    original_asset_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    canonical_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    timeline: Timeline
    tracks: tuple[int, ...]
    notes: tuple[Note, ...]
    pedal_events: tuple[PedalEvent, ...]
    warnings: tuple[WarningCount, ...]

    def canonical_payload(self) -> dict[str, Any]:
        # Explicit export convenience, not used by the bounded hashing path.
        data = self.model_dump(mode="json", exclude={"original_asset_hash", "canonical_hash"})
        data["timeline"].pop("duration_us")
        return data
