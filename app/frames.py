"""
Frame extraction and candidate ranking from a zone video.

This is the "messy footage" reality check: instead of trusting whatever frame
comes first, we sample across the clip, score each candidate for blur and
glare, and let the agent loop pull candidates best-first. A reshoot decision
in agent.py is really just "give me the next candidate down the ranked list."
"""
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import List

import cv2
import numpy as np

from app.config import STORAGE_DIR, CANDIDATE_FRAMES_PER_ZONE


@dataclass
class FrameCandidate:
    path: str
    timestamp_sec: float
    blur_score: float   # higher = sharper
    glare_score: float  # higher = more overexposed/glare
    rank_score: float


def _blur_score(gray: np.ndarray) -> float:
    # Variance of the Laplacian: a sharp, in-focus frame has high-frequency
    # edges everywhere; a blurred one doesn't. Standard, cheap blur proxy.
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _glare_score(gray: np.ndarray) -> float:
    # Fraction of near-saturated (blown-out) pixels — cheap stand-in for
    # "glare on the cooler glass" without needing a trained model.
    overexposed = (gray > 245).sum()
    return float(overexposed) / gray.size


def extract_candidate_frames(
    video_path: str,
    session_id: str,
    zone: str,
    max_candidates: int = CANDIDATE_FRAMES_PER_ZONE,
) -> List[FrameCandidate]:
    """
    Uniformly sample up to `max_candidates` frames across the clip, score
    each for sharpness/glare, save the sharp+non-glared ones to disk, and
    return them ranked best-first.
    """
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return []

    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    if total_frames <= 0:
        cap.release()
        return []

    sample_indices = np.linspace(0, total_frames - 1, num=min(max_candidates * 3, total_frames), dtype=int)
    out_dir = Path(STORAGE_DIR) / session_id / zone
    out_dir.mkdir(parents=True, exist_ok=True)

    scored: List[FrameCandidate] = []
    for idx in sample_indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        blur = _blur_score(gray)
        glare = _glare_score(gray)
        # Rank sharp + non-glared frames highest; glare is penalized hard
        # since a glare-blown region can't be read regardless of sharpness.
        rank = blur * (1.0 - min(glare * 4.0, 0.95))
        fname = f"{uuid.uuid4().hex[:8]}.jpg"
        fpath = out_dir / fname
        cv2.imwrite(str(fpath), frame)
        scored.append(FrameCandidate(
            path=str(fpath),
            timestamp_sec=float(idx) / fps,
            blur_score=blur,
            glare_score=glare,
            rank_score=rank,
        ))

    cap.release()
    scored.sort(key=lambda c: c.rank_score, reverse=True)

    # Keep only the top max_candidates on disk; delete the rest to save space.
    keep, drop = scored[:max_candidates], scored[max_candidates:]
    for c in drop:
        try:
            Path(c.path).unlink(missing_ok=True)
        except OSError:
            pass

    return keep
