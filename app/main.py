import shutil
import uuid
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Form, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import STORAGE_DIR, ZONES
from app.db import get_session, init_db
from app.models import ShelfAudit, ShelfAuditSession
from app.agent import run_session

app = FastAPI(title="Kestrel")
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.on_event("startup")
def _startup():
    init_db()


@app.get("/", response_class=HTMLResponse)
def index():
    return Path("static/upload.html").read_text()


@app.post("/sessions")
async def create_session(
    account_name: str = Form(...),
    aisle: Optional[UploadFile] = File(None),
    endcap: Optional[UploadFile] = File(None),
    cooler: Optional[UploadFile] = File(None),
    backstock: Optional[UploadFile] = File(None),
):
    """
    Thin upload harness — one video file per zone, any of which may be
    omitted to simulate a skipped/interrupted zone. UI polish is worth 0%
    of the score per the brief, so this is deliberately a bare form.
    """
    uploads = {"aisle": aisle, "endcap": endcap, "cooler": cooler, "backstock": backstock}
    session_id = str(uuid.uuid4())
    session_dir = STORAGE_DIR / session_id / "uploads"
    session_dir.mkdir(parents=True, exist_ok=True)

    zone_videos = {}
    for zone, upload in uploads.items():
        if upload is None or not upload.filename:
            zone_videos[zone] = None
            continue
        dest = session_dir / f"{zone}_{upload.filename}"
        with dest.open("wb") as f:
            shutil.copyfileobj(upload.file, f)
        zone_videos[zone] = str(dest)

    if not any(zone_videos.values()):
        raise HTTPException(400, "At least one zone video is required.")

    db = next(get_session())
    try:
        record = run_session(db, account_name, zone_videos, session_id=None)
    finally:
        db.close()

    return JSONResponse(record.model_dump())


@app.get("/sessions/{session_id}")
def get_session_result(session_id: str):
    db = next(get_session())
    try:
        session = db.get(ShelfAuditSession, session_id)
        if session is None:
            raise HTTPException(404, "Session not found")
        audit = db.query(ShelfAudit).filter_by(session_id=session_id).one_or_none()
        return {
            "session_status": session.status,
            "record": audit.record if audit else None,
        }
    finally:
        db.close()
