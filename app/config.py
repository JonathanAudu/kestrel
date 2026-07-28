import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://macbook@localhost:5432/kestrel")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest")
STORAGE_DIR = Path(os.getenv("KESTREL_STORAGE_DIR", "./storage")).resolve()
STORAGE_DIR.mkdir(parents=True, exist_ok=True)

ZONES = ["aisle", "endcap", "cooler", "backstock"]

# Confidence threshold below which the agent reflects and tries another action
# rather than accepting the read. Tuned loose on purpose: this is a demo corpus,
# not a calibrated production number (see README R4).
LOW_CONFIDENCE_THRESHOLD = 0.55
MAX_ATTEMPTS_PER_ZONE = 2
CANDIDATE_FRAMES_PER_ZONE = 8
FRAMES_PER_ATTEMPT = 3
