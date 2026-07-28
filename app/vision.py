"""
The perception layer: wraps a general-purpose vision-capable LLM as the
"see the shelf" tool the agent loop calls. Deliberately not a managed
shelf-recognition provider and not a trained detector — the brief steers
away from training anything, and the schema-filling/grounding logic here is
the part meant to be ours (see README "buy vs build").

Structured output is forced via Gemini's controlled generation (response
schema bound directly to the ZoneExtraction pydantic model), not by
regex-parsing free text out of a chat reply.
"""
import json
from pathlib import Path
from typing import List

from google import genai
from google.genai import types

from app.config import GEMINI_API_KEY, GEMINI_MODEL
from app.schema import ZoneExtraction

_SYSTEM_PROMPT = """You are Kestrel's perception module. You are shown several candidate frames \
from ONE zone of a single retail store visit (zone types: aisle, endcap, cooler, backstock). \
The frames may be blurry, glared, cropped, or shot at an angle — this is real field footage, not staged photography.

Fill the zone extraction schema from what is ACTUALLY visible. Rules:
- Never guess a brand, product, price, or SKU count you cannot actually read. If a facing is illegible, \
omit it or mark it unresolved with a reason — do not invent a plausible-looking value.
- A confident wrong answer is worse than an honest "unresolved". Set confidence low (<0.5) for anything \
you are inferring rather than clearly reading.
- Only report out_of_stocks for gaps you can actually see (an empty facing), not products you simply didn't \
notice in these frames.
- Do not hallucinate a planogram. If you can't tell what belongs in a gap, describe the gap without \
naming an expected product.
- overall_confidence is your own honest rollup for this zone's read, not an average that hides weak spots."""


def _image_part(path: str) -> types.Part:
    data = Path(path).read_bytes()
    return types.Part.from_bytes(data=data, mime_type="image/jpeg")


class VisionClient:
    def __init__(self):
        if not GEMINI_API_KEY:
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Add it to .env before running a real session."
            )
        self._client = genai.Client(api_key=GEMINI_API_KEY)

    def extract_zone(self, zone: str, frame_paths: List[str], sku_reference: List[dict]) -> ZoneExtraction:
        if not frame_paths:
            # No usable frames at all (e.g. corrupt/empty video) — return an
            # explicitly empty, low-confidence extraction rather than calling the model.
            return ZoneExtraction(
                zone=zone,
                overall_confidence=0.0,
                unresolved_notes=["No usable frames were extracted from this zone's video."],
            )

        contents: list = [
            f"Zone: {zone}\n"
            f"Known SKU reference list (brand/product/size) to match against, "
            f"not an exhaustive truth source:\n{json.dumps(sku_reference)}\n\n"
            f"Here are {len(frame_paths)} candidate frames from this zone, ranked "
            f"sharpest-and-least-glared first."
        ]
        for p in frame_paths:
            contents.append(_image_part(p))

        # Deliberately not caught here: a failed call (rate limit, network,
        # auth) is a different failure mode from a weak *content* read, and
        # the agent loop (agent.py._process_zone) needs to tell them apart —
        # retrying with more frames helps a weak read, not a dead API call.
        response = self._client.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=_SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=ZoneExtraction,
            ),
        )

        if not response.text:
            return ZoneExtraction(
                zone=zone,
                overall_confidence=0.0,
                unresolved_notes=["Vision model returned no structured extraction for this zone."],
            )

        data = json.loads(response.text)
        data["zone"] = zone
        return ZoneExtraction(**data)

    def generate_field_summary(self, record: dict) -> str:
        try:
            response = self._client.models.generate_content(
                model=GEMINI_MODEL,
                contents=f"Structured shelf-audit record:\n{json.dumps(record, default=str)}",
                config=types.GenerateContentConfig(
                    system_instruction=(
                        "You write the plain-language recap of a shelf audit for a field rep or account "
                        "owner. Be concrete and short: what's on shelf, what's out, what changed, and "
                        "crucially what the agent is unsure about. No fluff, no corporate tone."
                    ),
                ),
            )
        except Exception as exc:  # noqa: BLE001 - a failed summary shouldn't sink an otherwise-persisted audit
            return (
                f"Summary generation unavailable ({type(exc).__name__}) — see the "
                f"structured fields and per-zone notes above for what's actually known."
            )
        return (response.text or "Summary unavailable.").strip()
