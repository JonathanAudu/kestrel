"""
CLI runner for a full multi-zone session, without going through the web
upload harness. This is what the walkthrough recording should drive: point
it at real zone video files and watch the agent loop reason zone by zone.

Usage:
  python scripts/run_session.py --account "Corner Market #12" \\
      --aisle tests/videos/aisle.mp4 --endcap tests/videos/endcap.mp4 \\
      --cooler tests/videos/cooler.mp4 --backstock tests/videos/backstock.mp4

Resume an interrupted session:
  python scripts/run_session.py --resume <session_id> \\
      --account "Corner Market #12" --backstock tests/videos/backstock.mp4
  (zones already completed in that session are skipped; only newly-provided
  or previously-missing zones get processed)
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal, init_db
from app.agent import run_session


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--account", required=True)
    parser.add_argument("--aisle")
    parser.add_argument("--endcap")
    parser.add_argument("--cooler")
    parser.add_argument("--backstock")
    parser.add_argument("--resume", help="existing session_id to resume")
    parser.add_argument("--out", help="path to write the resulting JSON record")
    args = parser.parse_args()

    init_db()
    zone_videos = {
        "aisle": args.aisle,
        "endcap": args.endcap,
        "cooler": args.cooler,
        "backstock": args.backstock,
    }

    db = SessionLocal()
    try:
        record = run_session(db, args.account, zone_videos, session_id=args.resume)
    finally:
        db.close()

    payload = record.model_dump()
    print(json.dumps(payload, indent=2))
    print(f"\nsession_id: {payload['session_id']}", file=sys.stderr)
    print(f"zones completed: {payload['zones_completed']}", file=sys.stderr)
    print(f"zones flagged:   {payload['zones_flagged']}", file=sys.stderr)
    print(f"zones skipped:   {payload['zones_skipped']}", file=sys.stderr)

    if args.out:
        Path(args.out).write_text(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
