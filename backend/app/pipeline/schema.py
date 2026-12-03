"""Shared data model for candidates (pre-verification) and issues (final notes)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field

from .audio import AudioReport
from .faces import FaceReport
from .frames import FrameStore
from .llm import Ledger
from .media import VideoInfo
from .signals import Shot, SignalReport

Category = Literal["character", "continuity", "visual", "audio", "story"]
Severity = Literal["critical", "minor"]

CATEGORY_LABEL = {
    "character": "Character consistency",
    "continuity": "Continuity",
    "visual": "Visual defect",
    "audio": "Audio",
    "story": "Story",
}


@dataclass
class Evidence:
    t: float
    kind: str = "frame"                      # frame | crop
    box: tuple[float, float, float, float] | None = None
    label: str = ""

    def to_dict(self) -> dict:
        return {"t": round(self.t, 2), "kind": self.kind, "label": self.label,
                "box": [round(v, 4) for v in self.box] if self.box else None}


@dataclass
class Candidate:
    """Something an inspector or detector thinks may be wrong. Not shown until verified."""
    source: str
    category: Category
    subtype: str
    t: float
    description: str
    severity: Severity = "minor"
    confidence: float = 0.5
    end: float | None = None
    evidence: list[Evidence] = field(default_factory=list)
    shots: list[int] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)
    needs_visual_check: bool = True
    id: str = ""

    def to_dict(self) -> dict:
        return {"id": self.id, "source": self.source, "category": self.category, "subtype": self.subtype,
                "t": round(self.t, 2), "end": round(self.end, 2) if self.end is not None else None,
                "description": self.description, "severity": self.severity,
                "confidence": round(self.confidence, 2), "shots": self.shots,
                "evidence": [e.to_dict() for e in self.evidence]}


@dataclass
class ReviewContext:
    job_dir: Path
    src: Path
    info: VideoInfo
    signals: SignalReport
    faces: FaceReport
    audio: AudioReport
    frames: FrameStore
    ledger: Ledger
    progress: Callable[[str, str], None] = lambda stage, msg: None
    shot_log: dict[int, dict] = field(default_factory=dict)       # shot index -> structured log
    characters: dict[str, Any] = field(default_factory=dict)       # cluster id -> character profile
    hands: dict[float, list[tuple[float, float, float, float]]] = field(default_factory=dict)
    series: Any = None                                              # SeriesMatch when the series is recognised

    def who(self, cluster: int) -> str:
        """Character name for a face cluster when the series is known, else its cluster label."""
        if self.series is not None and cluster in self.series.names:
            return self.series.names[cluster]
        return f"C{cluster}"

    @property
    def shots(self) -> list[Shot]:
        return self.signals.shots

    def shot_at(self, t: float) -> Shot:
        for s in self.shots:
            if s.start <= t < s.end:
                return s
        return self.shots[-1]

    def safe_t(self, t: float, shot: Shot | None = None) -> float:
        """Clamp a time into the interior of its shot (avoid frames that straddle a cut)."""
        shot = shot or self.shot_at(t)
        margin = min(0.12, shot.duration / 3)
        return min(max(t, shot.start + margin), shot.end - margin)


def tc(t: float) -> str:
    t = max(0.0, t)
    return f"{int(t // 60)}:{t % 60:04.1f}"


# ---------------------------------------------------------------- model I/O ----
# Pydantic models used as structured-output schemas for Claude calls.

class Finding(BaseModel):
    ref: str = Field(description="The id of the image, crop or shot this finding is about, exactly as labelled.")
    subtype: str = Field(description="Short machine label, e.g. extra_fingers, face_change, prop_jump.")
    description: str = Field(description="One sentence a content strategist would write, naming who/what and what is wrong.")
    severity: Severity
    confidence: float = Field(ge=0, le=1)
