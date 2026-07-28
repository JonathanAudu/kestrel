# Kestrel — core perception loop

A working core loop for OgenticAI's take-home brief: point a phone at a shelf,
have an agent read it against a fixed schema, hold the thread across a
multi-zone store visit, and produce one honest structured audit tied to an
account.

## What this is

- **Perception**: a vision-capable LLM (Gemini, via `google-genai`) reads sampled
  frames from each zone's video and returns a structured, schema-shaped
  extraction — not a caption.
- **Agent loop**: a hand-rolled `plan -> act -> observe -> reflect` loop
  (`app/agent.py`) walks each zone, checks confidence, and decides to reshoot
  (pull the next-best candidate frames), flag (out of attempts, still weak),
  skip (zone never captured — dropped signal, interrupted session), or move
  on.
- **Persistence**: Postgres. Each zone's result is written the moment it's
  decided, which is what makes a session resumable after a real interruption.
- **Client**: a bare FastAPI upload form (`static/upload.html`) — one video
  file per zone. Zero styling on purpose (UI is worth 0% of the score).

## Architecture

```
app/
  config.py   env/config, thresholds
  models.py   SQLAlchemy tables: accounts, sku_reference, shelf_audit_sessions,
              zone_results, shelf_audits
  schema.py   Pydantic schema for the zone-level extraction and the final
              reconciled shelf-audit record (Section 03 of the brief)
  frames.py   OpenCV: samples a video, scores each candidate frame for
              blur (Laplacian variance) and glare (overexposed-pixel
              fraction), ranks best-first
  vision.py   wraps the vision-capable LLM as the perception tool; forces
              structured output via Gemini's controlled generation
              (response_schema bound to the pydantic model) so we get real
              JSON, not regex-parsed prose
  agent.py    the plan/act/observe/reflect loop + cross-zone reconciliation
              (share-of-shelf, duplicate-SKU-across-zones detection)
  main.py     FastAPI upload harness
scripts/
  init_db.py      creates tables, seeds a small accounts table + SKU reference
  run_session.py  CLI runner — point it at real zone video files; this is
                  what the walkthrough should drive
```

## How to run

```bash
cd kestrel
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Postgres (Homebrew, adjust for your setup)
brew services start postgresql@18
createdb kestrel

cp .env.example .env
# edit .env: set GEMINI_API_KEY to a real key

python scripts/init_db.py   # creates tables, seeds accounts + SKU reference

# Option A — CLI (recommended for the walkthrough)
python scripts/run_session.py --account "Corner Market #12" \
  --aisle tests/videos/aisle.mp4 \
  --endcap tests/videos/endcap.mp4 \
  --cooler tests/videos/cooler.mp4 \
  --backstock tests/videos/backstock.mp4

# Resume a session where a zone was skipped/interrupted:
python scripts/run_session.py --resume <session_id> \
  --account "Corner Market #12" --backstock tests/videos/backstock.mp4

# Option B — web upload harness
uvicorn app.main:app --reload
# open http://127.0.0.1:8000, upload one clip per zone (leave any zone
# empty to simulate it being skipped/interrupted)
```

Seeded accounts (resolve `--account` against one of these, or add your own
in `scripts/init_db.py`): `Corner Market #12`, `Riverside Grocers`,
`Downtown Express Mart`.

> `pip check` will flag `fastapi 0.104.1 requires anyio<4.0.0` vs. the
> `anyio 4.12.1` that `google-genai` pulls in. Verified this is a benign
> version-string mismatch, not an actual break — the server boots and both
> the upload endpoint and CLI runner work correctly against it.

## Buy / build / fake — where I drew the line

**Bought/wrapped**: the raw vision reasoning. A general-purpose vision-capable
LLM does the actual "looking" — reading pixels, matching against the SKU
reference list, reading price tags. I didn't wrap a separate managed
shelf-recognition provider or a dedicated OCR engine: for a 6-8 hour box, one
strong VLM call per zone does legible-price-tag OCR well enough, and adding a
second OCR pipeline "just in case" would have been the "hours sunk where it
doesn't matter" trap the brief warns about. If this were going to production
across thousands of stores, I'd revisit OCR as a corroborating signal for
price/compliance fields specifically — that's the one place a dedicated
engine plausibly earns its keep over VLM-only reads (see R4).

**Built (this is the actual submission)**: the schema, the confidence/honesty
layer, the agent loop (reshoot / flag / skip / move-on decisions), the
cross-zone reconciliation (duplicate-SKU detection, share-of-shelf rollup),
resumable per-zone persistence, and the plain-language summary generation.
This is the layer the brief says is the product, and it's real control flow,
not prompt dressing — see `app/agent.py`.

**Faked / out of scope for the time box** (see R5 below for morree):
- No live phone-camera capture — a thin file-upload harness stands in, as the
  brief explicitly allows.
- No fuzzy/embedding-based SKU matching (pgvector is set up in the schema
  design's shadow but not wired in) — reconciliation matches on exact
  brand/product/size string equality after lowercasing, which is naive but
  transparent, and cheap.
- Account resolution is exact-match-after-normalizing against a small seeded
  table, not fuzzy matching against a real CRM.

## Schema pushback (Section 03)

Kept the starting schema's field set, but changed shape in a few places:

1. **Per-observation confidence, not just a session-level number.** Every
   `SkuObservation`, `FacingRecord`, `PriceRead`, etc. carries its own
   `confidence`, and `SkuObservation` also carries `unresolved` +
   `unresolved_reason`. A single blanket confidence score per field name
   (e.g. one number for all of `skus_observed`) hides exactly the thing the
   brief cares about most — *which* SKU is shaky and *why* (occluded vs.
   illegible vs. ambiguous flavor variant) — so I pushed the confidence layer
   down to the observation level and roll it up only for the summary view.
2. **`position_and_facings` is a distinct list from `skus_observed`**, not a
   sub-field nested under each SKU. You can often count facings ("4 items in
   this block") without confidently reading the label — keeping them separate
   lets the agent report a facing count honestly even when the SKU identity
   itself is unresolved.
3. **`share_of_shelf` is computed from `position_and_facings`, not from
   `skus_observed` counts.** A SKU can be read once but represent several
   physical facings; facings are the correct denominator for a shelf-share
   number, not the count of distinct reads.

## Adaptability (Section 04 / R6)

Built in Python because it's the fastest path to real frame-level video
processing and every major VLM has a first-class SDK here — not because it's
my only stack. If this needed to move onto a Node/TypeScript production
stack tomorrow: the agent loop (`agent.py`) is the piece I'd port first and
carefully, since it's pure control flow with no Python-specific dependencies
— straightforward line-for-line in TS. `frames.py`'s blur/glare scoring
would need an OpenCV-for-Node equivalent (`opencv4nodejs`) or a rewrite
against a WASM image library; that's the part I'd de-risk first, since
frame-quality scoring is easy to get subtly wrong porting between libraries
with different color-space defaults. The Postgres schema and the vision
tool-use contract (JSON schema in, JSON out) are language-agnostic and
port as-is.

## What's been tested

Ran this against real footage, not just synthetic clips — four short
handheld videos of an actual fridge, since a full store visit wasn't
available during dev. Results (session `10576f45-c72f-4e83-bbf1-22be08b1f9b6`):

- **Aisle → completed.** Correctly read "Table Water 500cl," 2 facings,
  eye-level, confidence 0.9 — a specific, real SKU read, not a guess.
- **Cooler → completed.** Correctly identified the cooler as empty and
  raised a `compliance_flags` entry for it, instead of inventing contents.
- **Backstock → completed.** Correctly identified as just a plastic bag,
  no real stock — again, no invented planogram.
- **Endcap → flagged**, with an honest, specific reason surfaced all the way
  to the top-level record: *"Unable to identify any products due to extreme
  darkness and visual obstruction from plastic bags."* This is the real
  "weak read, decided what to do about it" moment — no reshoot frames left
  to try, so it flagged rather than guessed.

Two real bugs surfaced and got fixed during this testing, not left as
known issues:

1. **Rate limits were silently indistinguishable from weak content reads.**
   An earlier run hit Google's free-tier daily quota (429, "20 requests/day"
   for the model in use that day) mid-session. Before the fix, that failure
   landed in the same `flagged` bucket as a genuine low-confidence read —
   which is dishonest in a different way than a hallucinated SKU: it makes
   an infrastructure problem look like a content problem. Fixed by giving
   `_process_zone` (`app/agent.py`) a distinct `error` status: a failed
   vision *call* stops immediately (retrying more frames doesn't fix a dead
   API), while a weak *read* still gets its reshoot attempts. `zones_error`
   is now a separate field from `zones_flagged` on the final record.
2. **The zone-level "why" wasn't reaching the top-level record.** Each
   zone's extraction already carried a `notes`/`unresolved_notes` reason,
   but `_reconcile` was only counting zones into buckets, not surfacing the
   actual reason text — you'd know a zone was flagged but not why without
   querying `zone_results` in Postgres directly. Fixed by threading each
   flagged/error zone's real reason into the final record's `notes` field
   (see the endcap example above), so both the rep-facing summary and the
   raw JSON carry it.

Also caught while testing on real footage: `share_of_shelf` currently keys
off the string `sku_label.split(" ")[0]` as a stand-in for "brand" — on the
real read that produced `{"Table": 100.0}` instead of a proper brand name,
because "Table Water" isn't in the format `<Brand> <Product>`. That's a
real, known rough edge worth naming honestly in R5 rather than hiding.

Frame extraction, the Pydantic schema, and cross-zone reconciliation were
also verified directly against hand-built fake data before the real run
(share-of-shelf math, duplicate-SKU-across-zones detection, zone bucketing)
— see git history / conversation for that pass if useful context.

Not yet tested: a real process-kill-mid-session interruption (the resume
logic is verified by code review and by the fact that zone persistence
happens immediately per zone, but not by actually killing the process
mid-run and resuming it) — worth doing once if there's time left in the
box, since it's literally the R3 scenario.

---

## Reflection (R1-R6) — grounded in the real run, personalize before sending

**R1 — Latency & cost.** The real run made 4 vision calls (one per zone, no
zone needed a second reshoot attempt this time) plus one summary call — each
zone call carries 1-3 images and the full JSON schema, which is most of both
the latency and the cost; frame extraction (OpenCV, local) is nearly free by
comparison. I also hit a very real cost constraint mid-project: Google's
free-tier quota is 20 requests/day *per model* — burned through it on one
model during dev and switched the default to `gemini-flash-lite-latest`,
a separate quota bucket. That's a real tradeoff, not a hypothetical one:
lite models are cheaper and faster but I haven't measured whether they read
labels as reliably as the full model on genuinely hard frames (glare, small
text) — that calibration pass didn't happen in this time box. To halve
latency: cut `FRAMES_PER_ATTEMPT` and lean harder on the blur/glare ranking
to send fewer, better frames instead of more "just in case." On-device, I'd
move frame scoring onto the phone before upload, so we only ever transmit
the frames worth reading.

**R2 — Failure modes.** Split into two failure classes I actually hit, not
just theorized about. Content-side: bad input degrades the read — the real
endcap clip was too dark and obstructed to read, and the agent correctly
said so instead of guessing (`overall_confidence: 0.0`, a specific reason,
zero fabricated SKUs). Infra-side: I hit a real 429 rate limit mid-session,
and initially it landed in the exact same `flagged` bucket as a genuine weak
read — which is its own kind of dishonesty, just one level up (making an
infrastructure failure look like a content judgment). Fixed by splitting
`error` out as a distinct zone status. The still-open failure mode is the
one I can't fix by inspection: a *confident wrong* read — nothing in this
loop catches a plausible-but-incorrect high-confidence answer today, only
plausible-but-*low-confidence* ones. That needs a held-out labeled set to
catch (R4), not more control flow.

**R3 — Offline & interruption.** Each zone's result is committed to
`zone_results` the moment that zone finishes, not batched at the end of the
session — verified this holds by checking the DB mid-run (aisle/cooler/
backstock rows existed as `completed` immediately, independent of whether
endcap succeeded). If the process dies or the rep loses signal mid-visit,
`run_session(..., session_id=<existing>)` reloads what's already decided and
only reprocesses zones still missing. Honest gap: I haven't actually killed
the process mid-run and resumed it — the persistence-per-zone behavior is
real and verified, but the specific "kill -9 mid-session, restart, resume"
scenario is verified by code inspection, not by doing it.

**R4 — Trust at scale.** The real run surfaced a concrete calibration
question worth naming, not a hypothetical one: the aisle SKU came back at
confidence 0.9 for "Table Water 500cl" — but `brand` was null on that same
observation. Is 0.9 right for a record that's missing a field? Right now
confidence reflects certainty about what *was* read, not a penalty for what
wasn't — that's a defensible design choice, but it's exactly the kind of
thing that needs a human-graded sample to validate rather than trusting my
intuition about it. At scale I'd measure agreement between the agent's
per-field confidence and ground truth on a periodically-audited sample, and
watch specifically for the model being confidently wrong in a *consistent*
way (e.g. always mis-splitting a certain label into brand/product) — that
shows up as systematic bias in an audit sample, not as scattered noise.

**R5 — Scope & ownership.** Didn't build: live phone capture (upload harness
stands in), fuzzy SKU matching, a real fuzzy account-resolution layer, and
any automated confidence-calibration loop (R4 is described, not
implemented). One rough edge the real run exposed directly: `share_of_shelf`
keys off `sku_label.split(" ")[0]` as a brand stand-in, and on "Table Water"
that produced `{"Table": 100.0}` — a real, visible bug in the naive
approach, not a hidden one. Handing the extraction layer to a teammate: the
risks are (1) `LOW_CONFIDENCE_THRESHOLD` and `MAX_ATTEMPTS_PER_ZONE` in
`config.py` are still guessed constants, not tuned against graded data, and
(2) the brand-parsing shortcut above will misfire on any label that isn't
`<Brand> <Product...>` — both are named here specifically so whoever's next
doesn't have to rediscover them the hard way.

**R6 — Adaptability.** Got real evidence for this claim partway through
building, not just an argument: I swapped the entire vision provider
(Anthropic → Gemini) mid-project without touching `agent.py`'s control flow
at all — only `vision.py` changed. That's the adaptability signal the brief
is asking about, demonstrated rather than asserted. Porting to a different
production stack entirely: the agent loop and schema port cleanly (pure
control flow, no Python-specific dependencies); `frames.py`'s blur/glare
scoring is the piece I'd redo carefully rather than blindly translate, since
frame-quality scoring is easy to get subtly wrong across libraries with
different color-space defaults.
