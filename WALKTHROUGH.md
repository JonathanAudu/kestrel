# Walkthrough script — target ~5 minutes

Record this live in a terminal + editor, no slides. The brief says they'll
pick a piece of your extraction or control logic and ask why it's there —
so know the file/line you're pointing at before you hit record, and say the
"why," not just the "what."

Fill in the `[...]` placeholders with what actually happens in your run —
don't script numbers you haven't seen yet.

---

## 0:00–0:20 — What Kestrel does (one breath, no slide)

"Kestrel watches a rep's shelf video, zone by zone, and turns it into a
structured audit instead of a form. The part I'm going to show is the agent
loop deciding what to do when a read comes back weak — that's the piece the
brief said matters most."

## 0:20–1:30 — Run one real session, end to end

Run the CLI on your real footage, live:

```bash
python scripts/run_session.py --account "Corner Market #12" \
  --aisle tests/videos/aisle.mp4 --endcap tests/videos/endcap.mp4 \
  --cooler tests/videos/cooler.mp4 --backstock tests/videos/backstock.mp4
```

While it runs, narrate what's happening, not what's printing:

"It's walking zones in a fixed order — aisle, endcap, cooler, backstock.
For each one it pulls the sharpest, least-glared frames out of the clip,
not just the first frame, then asks the model to fill the schema against
those. [Point at terminal] — that zone right there just came back low
confidence."

**[Fill in: which zone was weak, and why — glare on the cooler glass, an
off-angle shot, a cropped facing, whatever actually happened.]**

## 1:30–3:00 — The weak read, live: this is the part they said matters most

Pull up `app/agent.py`, function `_process_zone` (around line 60-90). Walk
the actual branch that fired:

"When the zone's confidence came back under 0.55, [config.py's
`LOW_CONFIDENCE_THRESHOLD`], it didn't just accept the read — it reflected:
pulled the next-best ranked frame batch and tried again. [Point to the
`while True` loop and the `offset += FRAMES_PER_ATTEMPT` line.] It gets
`MAX_ATTEMPTS_PER_ZONE` shots at this before it gives up and flags it instead
of guessing."

Then show the actual outcome for your run:

**[Fill in: did the second attempt clear the confidence bar, or did it get
flagged? Show the `rep_guidance` string it generated — read it out loud,
it's meant to be something a rep could act on mid-capture.]**

If a zone in your footage was deliberately skipped/interrupted, show that
branch too — `_process_zone`'s early return when `video_path` is missing —
and say the one line that matters: "it never invents a planogram for a zone
it didn't see; it just flags the gap."

## 3:00–4:00 — One tradeoff you own

Pick ONE of these — whichever you actually believe, don't just read mine:

- **Perception layer**: "I didn't wrap a separate OCR engine or a managed
  shelf-recognition provider — one vision-capable LLM call does the read
  and the price-tag OCR both. For a 6-8 hour box that's the right call; at
  thousands-of-stores scale I'd revisit dedicated OCR as a corroborating
  signal specifically for price/compliance fields, because that's the one
  place I'd want a second, cheaper, deterministic check against the model's
  read."
- **Confidence threshold**: "0.55 in `config.py` is a guess, not a
  calibrated number — I said so in the README on purpose. The honest answer
  is I don't know if it's right until it's run against real graded footage,
  which is exactly the kind of thing I'd flag rather than quietly ship."
- **Reconciliation**: "Same SKU showing up in both the aisle and the endcap
  isn't deduped — it's flagged as a note instead, because it might genuinely
  be stocked in both places for a promo. Collapsing it silently would be
  guessing at intent I don't have enough signal to guess at."

## 4:00–4:45 — What it's honest about not knowing

Show the `field_summary` output for your session and read the "unsure"
parts out loud — this is the field the brief calls "the honesty layer" and
it's worth spending real seconds on, not just flashing past it.

## 4:45–5:00 — Close

"That's the loop: plan the zones, act on ranked frames, observe the
confidence, reflect into reshoot/flag/skip/move-on. The parts I'd build next
are in the README's reflection — calibrating that threshold against real
graded data is the first one."

---

### Recording notes
- Terminal font size up before you hit record — small text is the #1 way a
  code walkthrough reads as sloppy on a fresh watch.
- Don't pre-run the session and then re-narrate a recording of the output —
  run it live or run it once just before recording and walk the actual
  terminal scrollback. A live decision reads as more credible than a replay.
- If a piece of your run behaved differently than every bullet above assumes
  (e.g. every zone came back confident on the first try), don't force a
  fake weak-read moment — say so, and either pick a rougher clip to
  re-record with, or talk through the cooler-glare/skipped-zone case as a
  hypothetical you've tested the branch for even though this particular run
  didn't hit it. Don't fabricate a result you didn't actually see.
