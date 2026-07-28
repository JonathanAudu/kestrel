"""
Pydantic models for the shelf-audit record (brief Section 03).

Two layers:
- ZoneExtraction: what one vision call returns for one zone/frame batch.
- ShelfAuditRecord: the final, reconciled, persisted record across all zones.

Confidence is per-field and per-observation, not a single session-level number —
the brief is explicit that a confident wrong answer is worse than an honest
"unsure", so every leaf observation carries its own confidence and every
collection can be empty/partial without the whole record failing.
"""
from typing import List, Optional, Dict
from pydantic import BaseModel, Field


class SkuObservation(BaseModel):
    brand: Optional[str] = None
    product: Optional[str] = None
    size_or_pack: Optional[str] = None
    facings: Optional[int] = None
    zone: str
    eye_level: Optional[bool] = None
    confidence: float = Field(ge=0, le=1)
    unresolved: bool = False
    unresolved_reason: Optional[str] = None


class OutOfStock(BaseModel):
    expected_label: str  # matched against sku_reference, or a free-text gap description
    zone: str
    confidence: float = Field(ge=0, le=1)


class FacingRecord(BaseModel):
    zone: str
    sku_label: str
    facings: int
    eye_level: bool
    confidence: float = Field(ge=0, le=1)


class CompetitorActivity(BaseModel):
    description: str
    zone: str
    confidence: float = Field(ge=0, le=1)


class PriceRead(BaseModel):
    sku_label: str
    price: Optional[str] = None
    zone: str
    confidence: float = Field(ge=0, le=1)


class ComplianceFlag(BaseModel):
    description: str
    zone: str
    severity: str = "info"  # info | warning


class ZoneExtraction(BaseModel):
    zone: str
    skus_observed: List[SkuObservation] = []
    out_of_stocks: List[OutOfStock] = []
    position_and_facings: List[FacingRecord] = []
    competitor_activity: List[CompetitorActivity] = []
    pricing: List[PriceRead] = []
    compliance_flags: List[ComplianceFlag] = []
    overall_confidence: float = Field(ge=0, le=1)
    unresolved_notes: List[str] = []
    notes: Optional[str] = None


class ShelfAuditRecord(BaseModel):
    store_account: str
    session_id: str
    skus_observed: List[SkuObservation] = []
    out_of_stocks: List[OutOfStock] = []
    position_and_facings: List[FacingRecord] = []
    share_of_shelf: Dict[str, float] = {}
    competitor_activity: List[CompetitorActivity] = []
    pricing: List[PriceRead] = []
    compliance_flags: List[ComplianceFlag] = []
    confidence: Dict[str, float] = {}  # per top-level field, aggregate
    field_summary: str = ""
    notes: Optional[str] = None
    zones_completed: List[str] = []
    zones_flagged: List[str] = []
    zones_skipped: List[str] = []
    zones_error: List[str] = []

    # Tool-use JSON schema for the "record_zone_extraction" forced tool call
    # (kept here so vision.py and this schema can't drift apart).
    @staticmethod
    def zone_extraction_tool_schema() -> dict:
        return ZoneExtraction.model_json_schema()
