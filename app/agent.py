"""
The core plan -> act -> observe -> reflect loop (brief Section 02.3).

plan    : decide zone order and how many candidate frames to draw on.
act     : call the vision tool on a batch of candidate frames for the zone.
observe : check the returned confidence (and frame-level blur/glare signal).
reflect : decide the next action per zone — reshoot (pull the next-best
          frame batch), flag (out of attempts, still weak), skip (zone never
          captured / interrupted), or move on (confidence cleared the bar).

Resumability: each zone's result is written to the DB the moment it's
decided, keyed by session_id. run_session() checks for existing ZoneResult
rows first and reuses them instead of recomputing — that's what lets a
session survive a dropped call or a killed process and pick back up.
"""
import os
from collections import defaultdict
from datetime import datetime
from typing import Dict, Optional

from sqlalchemy.orm import Session as DBSession

from app.config import ZONES, LOW_CONFIDENCE_THRESHOLD, MAX_ATTEMPTS_PER_ZONE, FRAMES_PER_ATTEMPT
from app.frames import extract_candidate_frames
from app.models import Account, SkuReference, ShelfAuditSession, ZoneResult, ShelfAudit
from app.schema import ZoneExtraction, ShelfAuditRecord
from app.vision import VisionClient


def resolve_account(db: DBSession, raw_name: str) -> Optional[Account]:
    normalized = raw_name.strip().lower()
    for acct in db.query(Account).all():
        if acct.name.strip().lower() == normalized:
            return acct
    return None


def _load_sku_reference(db: DBSession) -> list:
    return [
        {"brand": s.brand, "product": s.product, "size_or_pack": s.size_or_pack}
        for s in db.query(SkuReference).all()
    ]


def _process_zone(vision: VisionClient, session_id: str, zone: str, video_path: Optional[str],
                   sku_reference: list) -> tuple[str, ZoneExtraction, Optional[str], list]:
    """Returns (status, extraction, rep_guidance, frame_paths_used)."""
    if not video_path or not os.path.exists(video_path):
        # act: nothing to act on. observe: zone was never captured (dropped
        # signal / rep pulled away). reflect: don't hallucinate a planogram —
        # skip and flag it plainly instead.
        return (
            "skipped",
            ZoneExtraction(zone=zone, overall_confidence=0.0,
                            unresolved_notes=["Zone not captured this session."]),
            f"No footage for {zone} — likely skipped or interrupted. Revisit on next visit.",
            [],
        )

    candidates = extract_candidate_frames(video_path, session_id, zone)
    if not candidates:
        return (
            "flagged",
            ZoneExtraction(zone=zone, overall_confidence=0.0,
                            unresolved_notes=["Video file present but no usable frames could be decoded."]),
            f"Couldn't read any usable frames from the {zone} clip — reshoot.",
            [],
        )

    attempt = 1
    offset = 0
    extraction = None
    batch_used = []
    while True:
        batch = candidates[offset: offset + FRAMES_PER_ATTEMPT]
        if not batch:
            break
        batch_used = batch
        try:
            extraction = vision.extract_zone(zone, [c.path for c in batch], sku_reference)
        except Exception as exc:  # noqa: BLE001
            # observe: the tool itself failed to run (rate limit, network,
            # auth) — not a weak content read. reflect: reshooting more
            # frames won't fix a dead API call, so stop immediately instead
            # of burning another attempt/quota unit against a guaranteed
            # repeat failure, and report this distinctly from a genuine
            # low-confidence judgment.
            return (
                "error",
                ZoneExtraction(zone=zone, overall_confidence=0.0,
                                unresolved_notes=[f"{type(exc).__name__}: {exc}"]),
                f"Vision service error on {zone} ({type(exc).__name__}) — not a footage "
                f"problem, retry this zone once the service issue clears.",
                [c.path for c in batch_used],
            )
        if extraction.overall_confidence >= LOW_CONFIDENCE_THRESHOLD or attempt >= MAX_ATTEMPTS_PER_ZONE:
            break
        # reflect: weak read, more candidates available -> reshoot (pull next batch)
        offset += FRAMES_PER_ATTEMPT
        attempt += 1

    frame_paths = [c.path for c in batch_used]
    if extraction.overall_confidence >= LOW_CONFIDENCE_THRESHOLD:
        return "completed", extraction, None, frame_paths

    guidance = (
        f"Low-confidence read on {zone} (confidence {extraction.overall_confidence:.2f}) "
        f"after {attempt} attempt(s) — treat as provisional; reshoot straighter-on and closer."
    )
    return "flagged", extraction, guidance, frame_paths


def _reconcile(session_id: str, account_name: str, zone_results: list) -> ShelfAuditRecord:
    skus, oos, facings, competitor, pricing, compliance = [], [], [], [], [], []
    zones_completed, zones_flagged, zones_skipped, zones_error = [], [], [], []
    seen_sku_zones: Dict[tuple, set] = defaultdict(set)
    dup_notes, zone_reason_notes = [], []

    for zr in zone_results:
        if zr.status == "completed":
            zones_completed.append(zr.zone)
        elif zr.status == "flagged":
            zones_flagged.append(zr.zone)
        elif zr.status == "error":
            zones_error.append(zr.zone)
        else:
            zones_skipped.append(zr.zone)

        if not zr.extraction:
            continue
        ex = ZoneExtraction(**zr.extraction)

        # Surface *why* a flagged/error zone came back weak — a real content
        # judgment ("this isn't a shelf") reads very differently from an
        # infra failure ("rate limited"), and both were getting flattened
        # into the same generic "low-confidence read" note before this fix.
        if zr.status in ("flagged", "error"):
            reason = ex.notes or (ex.unresolved_notes[0] if ex.unresolved_notes else None)
            if reason:
                zone_reason_notes.append(f"{zr.zone} ({zr.status}): {reason}")
        for s in ex.skus_observed:
            key = (
                (s.brand or "").strip().lower(),
                (s.product or "").strip().lower(),
                (s.size_or_pack or "").strip().lower(),
            )
            if key != ("", "", ""):
                seen_sku_zones[key].add(s.zone)
            skus.append(s)
        oos.extend(ex.out_of_stocks)
        facings.extend(ex.position_and_facings)
        competitor.extend(ex.competitor_activity)
        pricing.extend(ex.pricing)
        compliance.extend(ex.compliance_flags)

    for key, zones in seen_sku_zones.items():
        if len(zones) > 1:
            brand, product, size = key
            dup_notes.append(
                f"{brand} {product} {size}".strip() + f" observed in multiple zones ({', '.join(sorted(zones))}) "
                "— counted in each; verify this isn't the same facing double-counted for share_of_shelf."
            )

    # share_of_shelf: total facings per brand across all zones, as a % of all facings seen.
    brand_facings: Dict[str, int] = defaultdict(int)
    total_facings = 0
    for f in facings:
        # sku_label is "brand product size" free text from the model; fall back to whole label as key
        brand_key = f.sku_label.split(" ")[0] if f.sku_label else "unknown"
        brand_facings[brand_key] += f.facings
        total_facings += f.facings
    share_of_shelf = {
        b: round(100.0 * n / total_facings, 1) for b, n in brand_facings.items()
    } if total_facings > 0 else {}

    def _avg_conf(items) -> float:
        vals = [i.confidence for i in items if getattr(i, "confidence", None) is not None]
        return round(sum(vals) / len(vals), 2) if vals else 0.0

    confidence = {
        "skus_observed": _avg_conf(skus),
        "out_of_stocks": _avg_conf(oos),
        "position_and_facings": _avg_conf(facings),
        "competitor_activity": _avg_conf(competitor),
        "pricing": _avg_conf(pricing),
    }

    notes_parts = dup_notes[:]
    if zones_skipped:
        notes_parts.append(f"Zones not captured this session: {', '.join(zones_skipped)}.")
    if zones_flagged:
        notes_parts.append(f"Zones with low-confidence reads: {', '.join(zones_flagged)}.")
    if zones_error:
        notes_parts.append(f"Zones that hit a vision service error (not a footage problem): {', '.join(zones_error)}.")
    notes_parts.extend(zone_reason_notes)

    return ShelfAuditRecord(
        store_account=account_name,
        session_id=session_id,
        skus_observed=skus,
        out_of_stocks=oos,
        position_and_facings=facings,
        share_of_shelf=share_of_shelf,
        competitor_activity=competitor,
        pricing=pricing,
        compliance_flags=compliance,
        confidence=confidence,
        notes="; ".join(notes_parts) if notes_parts else None,
        zones_completed=zones_completed,
        zones_flagged=zones_flagged,
        zones_skipped=zones_skipped,
        zones_error=zones_error,
    )


def run_session(
    db: DBSession,
    account_name: str,
    zone_videos: Dict[str, Optional[str]],
    session_id: Optional[str] = None,
) -> ShelfAuditRecord:
    """
    plan: resolve the session + account, load already-completed zones (resume),
    then walk ZONES in a fixed order, acting only on zones not yet done.
    """
    if session_id:
        session = db.get(ShelfAuditSession, session_id)
        if session is None:
            raise ValueError(f"No session found with id {session_id}")
    else:
        session = ShelfAuditSession(account_name_raw=account_name, status="in_progress")
        db.add(session)
        db.flush()

    account = resolve_account(db, account_name)
    session.account_id = account.id if account else None

    existing = {zr.zone: zr for zr in db.query(ZoneResult).filter_by(session_id=session.id).all()}
    sku_reference = _load_sku_reference(db)
    vision = VisionClient()

    for zone in ZONES:  # plan: fixed, sensible walk order — main set first, then promo, cold chain, back of house
        if zone in existing:
            continue  # resume: already decided in a prior run, don't re-spend a vision call
        video_path = zone_videos.get(zone)
        status, extraction, guidance, frame_paths = _process_zone(vision, session.id, zone, video_path, sku_reference)
        zr = ZoneResult(
            session_id=session.id,
            zone=zone,
            status=status,
            attempts=1,
            extraction=extraction.model_dump(),
            rep_guidance=guidance,
            frame_paths=frame_paths,
        )
        db.add(zr)
        db.flush()  # persist immediately — this row alone makes the zone resumable
        existing[zone] = zr

    all_zone_results = list(existing.values())
    record = _reconcile(session.id, account_name, all_zone_results)
    record.field_summary = vision.generate_field_summary(record.model_dump())

    audit = db.query(ShelfAudit).filter_by(session_id=session.id).one_or_none()
    video_paths = {z: p for z, p in zone_videos.items() if p}
    if audit is None:
        audit = ShelfAudit(session_id=session.id, account_id=session.account_id,
                            record=record.model_dump(), video_paths=video_paths)
        db.add(audit)
    else:
        audit.record = record.model_dump()
        audit.video_paths = video_paths

    session.status = (
        "completed"
        if not (record.zones_flagged or record.zones_skipped or record.zones_error)
        else "completed_with_flags"
    )
    session.updated_at = datetime.utcnow()
    db.commit()

    return record
