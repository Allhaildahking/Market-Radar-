"""Typed, dependency-light contracts for Market Radar dossier.v1 resources.

The shared Dossier contains no user identity or private trading state. User overlays
are separate resources and must be populated from a verified server-side principal.
"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Optional
import json

IMPACT_TIERS = {"HIGH", "MODERATE", "INFO"}
EDITORIAL_STATUSES = {"CURRENT", "UPDATED", "CORRECTED", "WALKED_BACK"}
EVIDENCE_CLASSES = {"OBSERVED", "OFFICIAL", "VERIFIED_STRUCTURAL", "STATISTICALLY_INFERRED", "UNCONFIRMED"}
WINDOW_LABELS = {"T+1m", "T+5m", "T+15m", "T+1h", "T+4h", "T+24h"}
WINDOW_STATUSES = {"PENDING", "RECORDED", "MISSING"}
MISSING_REASONS = {"NO_TICK_IN_TOLERANCE", "VENUE_DISCONNECTED", "MARKET_CLOSED", "SOURCE_UNAVAILABLE", "INVALID_PRICE"}


def _required(value: Any, name: str) -> None:
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ValueError(f"{name} is required")


def _timestamp(value: Optional[str], name: str, required: bool = False) -> None:
    if value is None:
        if required:
            raise ValueError(f"{name} is required")
        return
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an ISO-8601 timestamp") from None


@dataclass(frozen=True)
class Dossier:
    dossier_id: str
    cluster_key: str
    category: str
    impact: Mapping[str, Any]
    timestamps: Mapping[str, Any]
    provenance: Mapping[str, Any]
    editorial: Mapping[str, Any]
    resource_version: int = 1
    data_print: Optional[Mapping[str, Any]] = None
    market_reactions: Optional[Mapping[str, Any]] = None
    scenario_context: Optional[Mapping[str, Any]] = None
    second_order_exposure: Optional[list] = None
    schema_version: str = "dossier.v1"

    def __post_init__(self):
        for name in ("dossier_id", "cluster_key", "category"):
            _required(getattr(self, name), name)
        if self.schema_version != "dossier.v1":
            raise ValueError("unsupported Dossier schema_version")
        if self.resource_version < 1:
            raise ValueError("resource_version must be positive")
        if self.impact.get("tier") not in IMPACT_TIERS:
            raise ValueError("invalid impact tier")
        if self.impact.get("evidence_class") not in EVIDENCE_CLASSES:
            raise ValueError("invalid impact evidence_class")
        if self.editorial.get("status") not in EDITORIAL_STATUSES:
            raise ValueError("invalid editorial status")
        if int(self.editorial.get("current_revision", 0)) < 1:
            raise ValueError("editorial.current_revision must be positive")
        _timestamp(self.timestamps.get("ingested_at"), "timestamps.ingested_at", True)
        _timestamp(self.timestamps.get("source_published_at"), "timestamps.source_published_at")
        _timestamp(self.timestamps.get("last_updated_at"), "timestamps.last_updated_at", True)
        if self.data_print is not None and self.data_print.get("evidence_class") not in EVIDENCE_CLASSES:
            raise ValueError("invalid data_print evidence_class")
        if self.market_reactions is not None and self.market_reactions.get("evidence_class") != "OBSERVED":
            raise ValueError("market_reactions must be classified OBSERVED")

    def to_dict(self) -> dict:
        return json.loads(json.dumps({
            "schema_version": self.schema_version, "dossier_id": self.dossier_id,
            "cluster_key": self.cluster_key, "category": self.category,
            "resource_version": self.resource_version, "impact": self.impact,
            "timestamps": self.timestamps, "provenance": self.provenance,
            "editorial": self.editorial, "data_print": self.data_print,
            "market_reactions": self.market_reactions,
            "scenario_context": self.scenario_context,
            "second_order_exposure": self.second_order_exposure,
        }))

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "Dossier":
        return cls(**{key: value.get(key) for key in (
            "dossier_id", "cluster_key", "category", "impact", "timestamps",
            "provenance", "editorial", "resource_version", "data_print",
            "market_reactions", "scenario_context", "second_order_exposure",
            "schema_version") if key in value})


@dataclass(frozen=True)
class ReactionWindow:
    dossier_id: str
    symbol: str
    venue: str
    source: str
    quote_currency: str
    window_label: str
    target_ts_ms: int
    status: str = "PENDING"
    observed_ts_ms: Optional[int] = None
    observed_price: Optional[float] = None
    evaluated_at: Optional[str] = None
    missing_reason: Optional[str] = None

    def __post_init__(self):
        for name in ("dossier_id", "symbol", "venue", "source", "quote_currency"):
            _required(getattr(self, name), name)
        if self.window_label not in WINDOW_LABELS or self.status not in WINDOW_STATUSES:
            raise ValueError("invalid reaction window label or status")
        if self.status == "PENDING" and (self.evaluated_at or self.missing_reason):
            raise ValueError("pending windows cannot have evaluation metadata")
        if self.status == "RECORDED":
            if self.observed_ts_ms is None or self.observed_price is None or not self.evaluated_at or self.missing_reason:
                raise ValueError("recorded windows require observation and evaluation metadata")
        if self.status == "MISSING":
            if not self.evaluated_at or self.missing_reason not in MISSING_REASONS:
                raise ValueError("missing windows require evaluated_at and a valid missing_reason")


@dataclass(frozen=True)
class UserDossierState:
    user_id: str
    dossier_id: str
    bookmarked: bool = False
    read_at: Optional[str] = None
    custom_tags: tuple = field(default_factory=tuple)
    schema_version: str = "user_dossier_state.v1"

    def __post_init__(self):
        _required(self.user_id, "user_id")
        _required(self.dossier_id, "dossier_id")
        _timestamp(self.read_at, "read_at")


@dataclass(frozen=True)
class ThesisNote:
    note_id: str
    user_id: str
    dossier_id: str
    created_at: str
    decision: Mapping[str, Any]
    review: Optional[Mapping[str, Any]] = None
    schema_version: str = "thesis_note.v1"

    def __post_init__(self):
        for name in ("note_id", "user_id", "dossier_id"):
            _required(getattr(self, name), name)
        _timestamp(self.created_at, "created_at", True)
        _required(self.decision.get("action"), "decision.action")
        _required(self.decision.get("symbol"), "decision.symbol")
