import uuid
from datetime import datetime

from sqlalchemy import (
    Column, String, Integer, DateTime, ForeignKey, Text, JSON
)
from sqlalchemy.orm import relationship, declarative_base

Base = declarative_base()


def gen_uuid():
    return str(uuid.uuid4())


class Account(Base):
    __tablename__ = "accounts"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False, unique=True)
    external_ref = Column(String, nullable=True)


class SkuReference(Base):
    __tablename__ = "sku_reference"

    id = Column(Integer, primary_key=True)
    brand = Column(String, nullable=False)
    product = Column(String, nullable=False)
    size_or_pack = Column(String, nullable=True)


class ShelfAuditSession(Base):
    __tablename__ = "shelf_audit_sessions"

    id = Column(String, primary_key=True, default=gen_uuid)
    account_name_raw = Column(String, nullable=False)
    account_id = Column(Integer, ForeignKey("accounts.id"), nullable=True)
    status = Column(String, nullable=False, default="in_progress")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    zone_results = relationship("ZoneResult", back_populates="session")
    audit = relationship("ShelfAudit", back_populates="session", uselist=False)


class ZoneResult(Base):
    """
    One row per zone per session, written the moment that zone finishes.
    This is what makes a session resumable: on restart, run_session() reads
    existing ZoneResult rows for the session_id and skips zones already done.
    """
    __tablename__ = "zone_results"

    id = Column(Integer, primary_key=True)
    session_id = Column(String, ForeignKey("shelf_audit_sessions.id"), nullable=False)
    zone = Column(String, nullable=False)
    status = Column(String, nullable=False)  # completed | flagged | skipped
    attempts = Column(Integer, default=0)
    extraction = Column(JSON, nullable=True)
    rep_guidance = Column(Text, nullable=True)
    frame_paths = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    session = relationship("ShelfAuditSession", back_populates="zone_results")


class ShelfAudit(Base):
    """The final, reconciled structured record — Section 03 of the brief."""
    __tablename__ = "shelf_audits"

    id = Column(Integer, primary_key=True)
    session_id = Column(String, ForeignKey("shelf_audit_sessions.id"), nullable=False, unique=True)
    account_id = Column(Integer, ForeignKey("accounts.id"), nullable=True)
    record = Column(JSON, nullable=False)
    video_paths = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    session = relationship("ShelfAuditSession", back_populates="audit")
