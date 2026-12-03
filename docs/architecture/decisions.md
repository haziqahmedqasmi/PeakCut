# Decisions

Short records of the choices that future sessions should not silently undo.

## 2026-12-03 — Watch the picture, not only the words

**Decision.** A visual pass is on by default (`options.visual=True`). It runs locally and produces clip
candidates with no transcript. Speech selection still runs when there are at least eight words in a block.

**Why.** The mission requires silent gameplay highlights; the existing pipeline stopped when nobody talked.

**Consequence.** A file upload can run without an AI key; links and live recordings still require AI
because their speech path is the only gate. A silent visual clip sets `captions=False` and skips
caption listening; if words overlap it, captions stay on.
Speech picks are never replaced; both lists are merged and deduped.

## 2026-12-03 — One bounded vision call, never a frame pump

**Decision.** At most three frames go to an optional AI vision request. Its game name and event labels are
accepted only when confidence ≥0.55 and the moment is within 4 s of a measured event. Measured score and
boundaries are never changed.

**Why.** Cloud cost, latency, privacy and the laptop's lack of CUDA. Also, a model must not overrule the
signal measurements.

**Consequence.** With no AI configured, the pass is fully local. `visual_ai` can be turned off in the add
bar. Failures return `None` and the job continues.

## 2026-12-03 — Return 40–60 s clips with a 5-clip default

**Decision.** `DEFAULTS["max_clips"]` and the creator default are 5 (was 6). Lengths stay 15–60 s, with
the event context kept. The UI stepper offers 1–20.

**Why.** The mission asks for five clips by default and 20–40 s class moments. Existing users can change
it per video or per streamer; saved jobs keep their own options.

## 2026-12-03 — Conservative event names

**Decision.** The measured kinds are `victory`, `impact`, `combat`. Game-specific words appear in copy,
tags and game identity, not as separate detectors yet.

**Why.** Calling every burst a "boss" or every fast sequence a "parry" would be fabrication. Synthetic
tests cannot prove those labels on real footage.

**Consequence.** The product says less, but what it says is grounded in evidence. `docs/architecture/testing.md`
records the pending real-footage work.

## 2026-12-03 — Thumbnails are chosen, never automatic

**Decision.** `thumbs.py` builds real frames with the clip's words in wide and vertical shapes. A choice is
stored only on an explicit PUT from the page. Nothing is uploaded to a platform; no paid image service is
called.

**Why.** The mission forbids replacing thumbnails or publishing without approval, and a local, free path
works on this laptop.

**Consequence.** There is no generated-art thumbnail yet. When a provider is added, it must be explicit,
priced visibly, and behind the same approval step.

## 2026-12-03 — Cache analysis, recompute sound

**Decision.** `visual.json` caches picture events and game identity; sound events are computed fresh for
the chosen range.

**Why.** Picture analysis is the expensive part; sound transients depend on `range_start`/`range_end` and
are cheap.

## 2026-12-03 — Tests patch model readiness, not the product

**Decision.** `test_limits` and `test_asr_worker` patch the speech-model readiness check instead of
downloading 480 MB. `tests/run.py` puts local ffmpeg on PATH and sets UTF-8 output.

**Why.** The suite must run on a fresh Windows machine and in CI without network or a model download; the
tests are about limits and worker restarts, not model installation.
