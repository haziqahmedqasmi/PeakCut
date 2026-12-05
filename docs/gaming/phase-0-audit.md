# PeakCut Gaming Intelligence — Phase 0 Audit

**Date:** 2026-12-04  
**Branch:** `feature/gaming-intelligence` (created from local `dev`, HEAD `3429f4c`)  
**Status:** Phase 0 complete. No production code changed in this phase; this document is the only added file.

Status labels used here:

- **Implemented** — working and covered by existing code/tests.
- **Partial** — infrastructure exists but does not yet serve the new goal.
- **Missing** — not present.
- **Proposed** — recommended for a later phase.

---

## 1. Executive summary

PeakCut already has a strong local-first clipping pipeline: import/download, 16 kHz audio, sherpa-onnx
speech-to-text, an AI clip picker, a heuristic picture pass (motion/flash/results screens), sharp-sound
events, a fair job queue, ffmpeg/Pillow rendering, captions, scheduling and publishing.

It does **not** yet understand game-specific events, HUD state, boss attempts/phases, match progression,
missions, racing/sports/fighting events, or produce independent highlight collections. The existing
picture pass reports only `victory`, `impact` and `combat`, and its own documentation says it does not
read HUD text or run object detection (`docs/architecture/gameplay.md:103-109`).

The new engine can be added as a parallel layer:

- keep `jobs.py`, `vision.py`, `transcribe.py`, `render.py`, `posting.py` untouched in their current roles;
- add `studio/gaming/` for the event timeline, profiles, genre analyzers, scan windows and resource manager;
- write a new per-job `gaming.json` next to the existing `visual.json`;
- gate everything behind `PEAKCUT_GAMING=1` until validated.

The 20-clip restriction exists in **six independent places**, including a default `limit=20` inside
`highlights.candidates` that caps visual candidates before the job-level cap is even applied. Removing it
requires changing both backend limits and frontend steppers, plus pagination for large libraries.

---

## 2. Repository state inspected

**Repository distinction (confirmed):**

- The local repository at `C:\Users\BHANU\Downloads\peakcut` is the project being modified and remains
  the source of truth.
- `feature/gaming-intelligence` was created from **local `dev`** at `3429f4c`; it already contains the
  complete local customized PeakCut code.
- No second working copy or clone was made. No local code was replaced with upstream code.
- `origin` is the fork `https://github.com/vuyyuru-bhanu/PeakCut.git`. The original project URL in the
  code is `https://github.com/haziqahmedqasmi/peakcut` (`studio/config.py:178`).
- The original repository was inspected only through its public README/documentation, read-only, to
  plan future selective integration. No upstream files were fetched into the working tree and no
  `upstream` remote was added.
- **No upstream-only feature was imported in this work.** Everything implemented below builds on local
  modules. No external video editor is a dependency.

- Python 3.12.10; local `ffmpeg/bin/ffmpeg.exe` and `ffprobe.exe` present
- Existing suite: 72 test entries (`tests/run.py:58-130`), reported green as of 2026-12-03 (`CLAUDE.md`)

No fetch, pull, push, commit, reset or branch deletion was performed.

---

## 3. Existing architecture

```mermaid
flowchart TB
  subgraph Input
    UP[Upload] --> API
    LINK[YouTube / Twitch / Kick link] --> API
    LIVE[Live recording] --> API
  end
  API[studio/server.py] --> QUEUE[studio/jobs.py fair queue]
  QUEUE --> MEDIA[studio/media.py<br/>yt-dlp, ffprobe, 16 kHz PCM]
  MEDIA --> ASR[studio/transcribe.py<br/>sherpa-onnx, word timestamps]
  MEDIA --> VIS[studio/vision.py<br/>160x90 frames, signals]
  MEDIA --> AUD[studio/audioevents.py<br/>sharp transients]
  VIS --> GAME[studio/gameid.py<br/>title/creator/HUD/vision fusion]
  VIS --> HL[studio/highlights.py<br/>events -> candidates, copy, dedupe]
  AUD --> HL
  ASR --> BRAIN[studio/brain.py<br/>AI finds speech moments]
  GAME --> HL
  HL --> MERGE[jobs._run_job<br/>merge visual + speech, render]
  BRAIN --> MERGE
  MERGE --> RENDER[studio/render.py<br/>ffmpeg + Pillow, 9:16 / 16:9 / 1:1]
  RENDER --> CLIP[(clip mp4 + cover + ASS)]
  CLIP --> POST[studio/posting.py<br/>schedule, retries, history]
  POST --> EXT[YouTube / Instagram / TikTok]
```

### 3.1 Job pipeline

- Fair per-user queue, small tasks first: `studio/jobs.py:17-100`.
- Defaults and option limits: `studio/jobs.py:111-120`.
- Job creation and option merge: `studio/jobs.py:356-400`.
- Main run: source probe/download, audio extraction, transcription blocks, visual analysis, AI picking,
  merge, render: `studio/jobs.py:1200-1585`.
- Long-video block size and progressive threshold: `BLOCK = 10 min`, `PROGRESSIVE_FROM = 20 min`
  (`studio/jobs.py:1164-1165`); URL clip-piece mode above 40 min (`:1084`).
- Visual pass runs only when a whole source is local: `studio/jobs.py:1294-1317`.
- Clip cap is applied per block: `left = max_clips - len(job["clips"])` and `found[:left]`
  (`studio/jobs.py:1479-1504`).
- Render concurrency: `ThreadPoolExecutor(max(2, min(6, cpus // 3)))` (`studio/jobs.py:1389-1392`).

### 3.2 Speech

- sherpa-onnx transducer models; English Parakeet 0.6b, optional Arabic model; CPU by default
  (`studio/transcribe.py:20-31`).
- Multiple model copies on large machines; optional remote ASR worker (`studio/transcribe.py:69-77`).
- YouTube's own transcript is used when available; own model runs on clips only (`studio/config.py:124-126`).

### 3.3 Picture and sound heuristics

- Sampling: 160x90 RGB at 0.5–4 fps, max 14,000 samples (`studio/vision.py:41-48`, `:65-108`).
- Metrics: motion, edge, colour, brightness, red, white, histogram cut, 3×3 cells
  (`studio/vision.py:111-180`).
- Event kinds are deliberately conservative: `victory`, `impact`, `combat`
  (`studio/vision.py:258-338`).
- Sharp impacts from PCM: crest/high-frequency prominence (`studio/audioevents.py:18-114`).
- Candidates: lead/tail boundaries, overlap dedupe, grounded copy (`studio/highlights.py:88-179`).
- Game identity: video-typed > creator setting > title > vision > HUD hints; never invents
  (`studio/gameid.py:124-161`).
- Optional single vision call, max 3 frames, confidence ≥0.55, only labels existing moments
  (`studio/visionai.py:26-120`; `docs/architecture/decisions.md:17-27`).

### 3.4 Rendering

- Styles and layouts: `studio/render.py:15-29`, `:166-171`.
- Portrait fill/crop, gameplay facecam PIP, split/podcast layouts: `studio/render.py:511-546`, `:630-703`.
- Facecam detection by still borders, optional YuNet: `studio/facecam.py:1-45`.
- Podcast split screen with per-shot face grouping: `studio/split.py:1-29`.
- Captions via ASS, loudness normalisation, cover frame: `studio/render.py:673-800`.

### 3.5 Jobs, resources and storage

- System load monitor (CPU, free RAM, free disk), busy gate: `studio/load.py:14-16`, `:89-142`.
- Job queue admits more work only while the machine has room: `studio/jobs.py:32-37`.
- Live render workers and live limits: `studio/config.py:197-202`.
- Data folder and storage movement: `studio/storage.py:1-151`.
- SQL tables: users, sessions, usage, email tokens, feedback, notices, admin log
  (`studio/db.py:27-112`); social accounts, posts, creators and jobs are JSON files, not SQL.
- Per-job `job.json`, `words.json`, `visual.json`; per-user directories (`docs/architecture/overview.md:123-134`).

### 3.6 Live recording

- yt-dlp resolves the stream address; ffmpeg records 6-second MPEG-TS pieces plus raw PCM
  (`studio/live.py:21`, `:456-477`).
- Optional recorder service survives app restarts (`studio/capture.py:1-14`, `:133-141`;
  `studio/recorder.py:93-119`).
- Rolling buffer, segment clock repair, clip making from buffer: `studio/live.py:488-547`, `:865-960`.
- This is reusable as the live ingestion path for the new engine.

---

## 4. Components reusable for Gaming Intelligence

| Need | Existing component | Reuse assessment |
|---|---|---|
| Video decode/seek/cut | ffmpeg + ffprobe (`studio/media.py:116-124`, `:371-392`) | Direct reuse |
| Long-video windowing | 10-minute transcript blocks (`studio/jobs.py:1164-1165`, `:1457-1548`) | Extend with gaming windows |
| Frame sampling | `vision.sample` (`studio/vision.py:65-108`) | Reuse; make fps/resolution quality-configurable |
| Scene cuts | histogram `cut` signal (`studio/vision.py:131-136`, `:309-310`) | Reuse; optional PySceneDetect later |
| Sound events | `audioevents.events` (`studio/audioevents.py:83-114`) | Reuse |
| Speech | `transcribe` + `words.json` | Reuse |
| Evidence/confidence | event dicts with `score`, `evidence` (`studio/vision.py:320-332`) | Extend into schema |
| Game identity | `gameid.identify` (`studio/gameid.py:124-161`) | Reuse as profile selector |
| Candidate generation | `highlights.candidates` (`studio/highlights.py:152-179`) | Extend; remove default 20 |
| Fair queue | `_FairQueue` (`studio/jobs.py:17-100`) | Reuse |
| Load monitor | `load.py` (`studio/load.py:14-16`, `:126-142`) | Reuse as sensor, add policy layer |
| Cache | `visual.json` freshness (`studio/vision.py:405-427`) | Add `gaming.json` |
| Rendering | `render.render_clip` (`studio/render.py:673-800`) | Reuse |
| Facecam/reframe | `facecam`, `split` | Reuse; add per-shot subject tracking later |
| Live capture | `live.py` + `capture.py` + `recorder.py` | Reuse |
| AI routing | `ai.py` only entry point (`studio/ai.py:34-54`, `:81-114`) | Must reuse; no direct provider calls |

---

## 5. Existing limitations and the 20-clip restriction

### 5.1 What the current system cannot do

- No HUD OCR. `gameid.HUD_HINTS` consumes text but nothing reads HUD text from frames
  (`studio/gameid.py:25-37`; `docs/architecture/gameplay.md:103-109`).
- No boss health bars, phases, attempts, deaths, retries or encounter grouping.
- No match/kill/knock/squad/zone/remaining-player understanding.
- No mission, objective, cutscene or story timeline.
- No racing/sports/fighting event model.
- No event parent/child relationship or persistent timeline beyond `visual.json` events.
- No independent output collections.
- No perceptual similarity/dHash; overlap is time-based only (`studio/highlights.py:182-203`).
- No pagination for jobs or clips: `GET /api/jobs` returns all, `jobs.public` returns every clip
  (`studio/server.py:915-922`; `studio/jobs.py:170-185`).
- No central resource-mode policy (Eco/Balanced/Performance); only a busy gate and fixed worker counts.
- No game/genre selector UI beyond the optional `game` text field.

### 5.2 Every source of the 20-clip restriction

| # | Location | What it does |
|---|---|---|
| 1 | `studio/jobs.py:111` | `DEFAULTS["max_clips"] = 5` |
| 2 | `studio/jobs.py:120` | `LIMITS["max_clips"] = (1, 20)` |
| 3 | `studio/jobs.py:140-142` | `clean_options` clamps any request to 1–20 |
| 4 | `studio/jobs.py:1479-1484` | Block loop stops when `len(job["clips"]) >= max_clips` |
| 5 | `studio/jobs.py:1501-1504` | Visual candidates sliced to `max(1, left)` |
| 6 | `studio/brain.py:411` | `find_clips(..., max_clips=6)` default |
| 7 | `studio/brain.py:458-459` | AI picker stops at `max_clips` |
| 8 | `studio/creators.py:20` | Creator default `max_clips: 5` |
| 9 | `studio/creators.py:163` | Campaign rule clamp `max_clips: (1, 20)` |
| 10 | `studio/creators.py:432` | Creator numeric clamp `max_clips: (1, 20)` |
| 11 | `studio/highlights.py:152-153` | `candidates(..., limit=20)` default |
| 12 | `studio/highlights.py:179` | `return out[:limit]` |
| 13 | `studio/gameplay.py:128-135` | Calls `highlights.candidates` without a limit → 20 |
| 14 | `web/index.html:3391` | Campaign rule stepper max 20 |
| 15 | `web/index.html:3605` | Upload "How many" stepper max 20 |
| 16 | `web/index.html:4338` | Creator "Clips per video" input (backend clamps to 20) |
| 17 | `web/index.html:4385` | Creator/campaign rules stepper max 20 |
| 18 | `web/index.html:4488` | Campaign rules numeric max 20 |
| 19 | `tests/test_campaign_rules.py:51-52` | Test asserts 999 clamps to 20 |
| 20 | `docs/architecture/decisions.md:29-35` | Records the 5 default and 1–20 UI range |

There is **no SQL constraint** and **no queue count limit**; the cap is entirely validation + candidate
slicing + UI. `highlights.choose` also has default `limit=10` (`studio/highlights.py:193`), but the job
passes an explicit limit, so it is not the 20 source.

### 5.3 Other existing limits relevant to scale

- `MAX_ACTIVE_JOBS_PER_USER = 5` (`studio/config.py:198`).
- `JOB_WORKERS` defaults to CPU count, gated by load (`studio/config.py:197`; `studio/jobs.py:32-37`).
- `LIVE_RENDER_WORKERS` 2–4 (`studio/config.py:202`).
- ASR copies/threads and remote inflight slots (`studio/transcribe.py:20-31`, `:69-77`).
- No total clip/collection cap; no pagination.

---

## 6. Technology-selection report

Recommendation: **add no new heavy dependency in Phase 1.** Use the existing stack; introduce OCR and
optional scene/similarity components behind adapters only when a phase needs them.

| Capability | Recommended now | Alternatives considered | Licensing / Windows / CPU | Decision |
|---|---|---|---|---|
| Decode, cut, render | Existing ffmpeg/ffprobe | — | Already bundled; Windows path handling exists | Reuse |
| Frame sampling / signals | Existing `vision.py` + numpy | OpenCV per-frame loops | numpy BSD; OpenCV Apache-2.0 if needed | Reuse |
| Speech | Existing sherpa-onnx | faster-whisper, Whisper.cpp, cloud ASR | sherpa-onnx Apache-2.0; CPU; models 480 MB / 107 MB already | Reuse |
| Scene cuts | Existing histogram cut + motion | PySceneDetect (BSD-3), ffmpeg `select=gt(scene)` | PySceneDetect BSD-3, small; ffmpeg already present | Start with existing; adapter later |
| Audio events | Existing `audioevents.py` | librosa (ISC), essentia (AGPL), neural audio | No new dep needed | Reuse |
| OCR | Adapter; optional Tesseract 5 via subprocess | RapidOCR (Apache-2.0, ONNX), PaddleOCR (Apache-2.0, heavy), EasyOCR (Apache-2.0, torch), cloud vision | Tesseract Apache-2.0; Windows builds available; RapidOCR ~tens of MB; PaddleOCR much heavier; EasyOCR requires torch | Phase 2 adapter; default null backend |
| Similarity | Implement dHash/pHash with numpy + Pillow | `imagehash` (BSD), embeddings (torch) | No new dep; CPU-light | Phase 3 |
| Local reasoning | Existing AI router; optional Ollama/LM Studio | Direct provider calls, local LLM bundled | User-configured; no hard-coded provider | Reuse only |
| Game/event model | Rule + evidence fusion, no neural action model | Video classifiers, transformers | Avoid heavy models until benchmarked | Phase 1–2 |
| Live ingestion | Existing yt-dlp + ffmpeg segmented recorder | New HLS library | Already present | Reuse |

**Do not add** PaddleOCR, EasyOCR, PyTorch, or a bundled LLM in Phase 1. No large model download is needed
for the foundation.

### 6.1 OCR recommendation detail

- Define `studio/gaming/adapters/ocr.py` with `read(frame, regions) -> list[TextBlock]`.
- Default backend: **none** (returns no text; no false claims).
- Optional backend: **Tesseract 5** invoked as a subprocess, so PeakCut does not import a Python OCR
  package. The user installs Tesseract; PeakCut detects it and reports "not installed" honestly.
- Evaluate **RapidOCR** later if a self-contained OCR is required; model size and licence must be
  documented before adoption.
- Never let OCR text override measured events; it is evidence with a confidence score.

### 6.2 Advanced editing

- No external video editor is a dependency, and no external editor is launched or contacted.
- Future editing work is native PeakCut functionality or an independently evaluated alternative that
  passes the same licence, Windows, CPU-only and local-first requirements.
- Keep any future editor behind a PeakCut-owned interface; it must never be required to start, clip or
  publish.

---

## 7. Proposed Gaming Intelligence architecture

```mermaid
flowchart TB
  JOB[jobs._run_job] --> FLAG{PEAKCUT_GAMING=1?}
  FLAG -- no --> OLD[existing pipeline unchanged]
  FLAG -- yes --> SCAN[gaming.scanner<br/>windowed scan + cache]
  SCAN --> SIG[existing vision signals]
  SCAN --> AUD[existing audio events]
  SCAN --> ASR[existing transcript]
  SCAN --> OCR[gaming.adapters.ocr<br/>optional, null default]
  SIG --> EV[event timeline]
  AUD --> EV
  ASR --> EV
  OCR --> EV
  EV --> ENGINE[gaming.engine<br/>profile selection + analyzers]
  ENGINE --> SOUL[soulslike]
  ENGINE --> BR[battle royale]
  ENGINE --> OW[open world]
  ENGINE --> SH[shooter]
  ENGINE --> RA[racing]
  ENGINE --> SP[sports]
  ENGINE --> FG[fighting]
  ENGINE --> SV[survival / horror]
  SOUL --> TL[gaming.json<br/>encounters, attempts, phases]
  BR --> TL
  OW --> TL
  SH --> TL
  RA --> TL
  SP --> TL
  FG --> TL
  SV --> TL
  TL --> COLL[collections / candidates]
  COLL --> EXIST[existing render + publish]
```

### 7.1 Package layout (proposed)

```text
studio/gaming/
  __init__.py
  schema.py          # Event, Attempt, Encounter, Timeline; IDs, confidence, evidence, corrections
  profiles.py        # GameProfile, GenreProfile, registry, generic fallback, selection
  profiles_data.py   # data-only profiles (Elden Ring, BGMI/PUBG, GTA V, generic, ...)
  timeline.py        # gaming.json read/write, window merge, queries, corrections
  resources.py       # Eco/Balanced/Performance budgets + analysis quality + semaphores
  scanner.py         # long-video windows over existing vision/audio/transcript; resume + cache
  engine.py          # orchestration and analyzer dispatch
  duplicates.py      # overlap, dHash/pHash, continuity rules
  adapters/
    __init__.py
    ocr.py           # interface + null backend + optional Tesseract
  genres/
    __init__.py
    base.py          # Analyzer protocol
    soulslike.py
    battle_royale.py
    open_world.py
    shooter.py
    racing.py
    sports.py
    fighting.py
    survival_horror.py
```

### 7.2 Event model (minimum fields)

```json
{
  "id": "ev_...",
  "job": "20261204-...",
  "user": "u_...",
  "game": "Elden Ring",
  "genre": "soulslike",
  "profile": "elden-ring",
  "kind": "boss_phase",
  "start": 1234.5,
  "end": 1260.0,
  "peak": 1248.0,
  "score": 87,
  "confidence": 0.78,
  "source": "measured|inferred|manual|vision|ocr|speech|audio",
  "method": "vision.healthbar+ocr.region",
  "evidence": ["boss health bar changed", "second phase music"],
  "parent": "enc_...",
  "related": ["ev_..."],
  "attempt": "att_...",
  "phase": "phase_2",
  "corrections": [{"by": "user", "at": 176..., "field": "start", "from": 1234.5, "to": 1236.0}]
}
```

Attempts and encounters are parents, not duplicate clips:

```json
{
  "encounter_id": "enc_...",
  "boss": "Malenia, Blade of Miquella",
  "attempts": [
    {"attempt_id": "att_1", "number": 1, "start": 100.0, "end": 180.0,
     "outcome": "failed", "highest_phase": 1, "death": 178.0, "confidence": 0.8},
    {"attempt_id": "att_15", "number": 15, "start": 5400.0, "end": 5700.0,
     "outcome": "victory", "highest_phase": 3, "confidence": 0.9}
  ],
  "progression": ["phase_1", "phase_2", "phase_3"],
  "confidence": 0.8,
  "evidence": ["boss bar reset", "death screen", "respawn"]
}
```

### 7.3 Profile system

A profile is data, not code:

- game name, aliases, genre, confidence thresholds;
- relevant HUD regions (normalised coordinates) and OCR rules;
- event categories and evidence weights;
- audio cues (where safe), gameplay mechanics;
- boss/attempt/phase strategies where applicable;
- highlight preferences, context lead/tail, suggested output formats.

Profiles select in this order: user correction → exact game profile → genre fallback → generic fallback.
Adding a game is a data row; adding a genre is a module implementing `Analyzer`.

### 7.4 Confidence and honesty policy

Every event must carry: timestamp/range, kind, evidence, confidence, method, and source. Multi-source
agreement raises confidence; a single kill-feed entry, health-bar change, scene cut or loud sound does
not. Uncertain events are marked `needs_review`. The UI and docs must distinguish Planned / Prototype /
Experimental / Implemented / Tested / Verified.

---

## 8. Resource manager design

Existing `load.py` is the sensor; the new `gaming.resources` is the policy layer.

| Mode | CPU target | PeakCut RAM budget | Default concurrency |
|---|---:|---:|---|
| Eco | 20–30% | 4 GB | 1 scan, 1 render, 1 OCR worker, low ASR copies |
| Balanced | 40–55% | 7 GB | 2 scans, 2–3 renders, 2 OCR workers |
| Performance | 60–75% | 10 GB | up to existing job/render limits |

Analysis quality is independent: Standard / High / Thorough controls sampling fps, frame size, OCR
cadence, audio hop and window overlap. Eco + Thorough is supported; it simply takes longer.

Requirements:

- central semaphores for scan, OCR, ASR, AI, render;
- ffmpeg `-threads` caps;
- defer optional OCR/AI when `load.busy()` or memory is low;
- pause/resume/cancel;
- persist stage checkpoints in `gaming.json`;
- never kill unrelated processes; never consume all CPU/RAM;
- keep the web loop responsive (existing `anyio` thread limit at `studio/server.py:60`).

---

## 9. Data architecture and migration

Phase 1 needs **no SQL migration**:

- `gaming.json` per job: timeline, windows completed, profile, corrections, cache keys.
- Existing `job.json` remains the source of truth for clips.
- Existing `visual.json` stays as the picture cache.
- Links: `user_id` + `job_id` + optional `clip_id`; all paths already scoped by `ctx.uid()`.
- Do not copy an active SQLite DB without WAL/SHM; not needed for Phase 1.

Later, if cross-video queries are required, add SQL tables (events, encounters, attempts) with a
non-destructive migration and backup; ask before destructive changes.

---

## 10. Upstream strategy

- Current `origin` is the fork `vuyyuru-bhanu/PeakCut`, not the original.
- The original project URL is `https://github.com/haziqahmedqasmi/peakcut` (`studio/config.py:178`).
- Proposed: add it as `upstream` after authorization:
  `git remote add upstream https://github.com/haziqahmedqasmi/peakcut.git`
- Do not fetch/pull/push without authorization.
- Future integrations use a separate branch from stable `dev`, selective merges, regression tests and an
  integration report. Never overwrite custom files blindly.

---

## 11. Implementation roadmap

### Phase 0 — this audit (done)
Repository protection, architecture audit, limit audit, technology report, roadmap, testing plan.

### Phase 1 — foundation (next)
- `schema.py`, `profiles.py`, `timeline.py`, `resources.py`, `scanner.py`, `engine.py`.
- Generic profile + selection from `gameid`/`games.py`.
- `gaming.json` persistent timeline; window merge; cache.
- `PEAKCUT_GAMING=1` additive hook in `jobs.py`; existing pipeline unchanged when off.
- Tests: schema, profile selection, timeline merge, window boundaries, resource budgets, flag-off regression.
- Exit: no user-visible change with flag off; `gaming.json` produced with flag on for a synthetic video.

### Phase 2 — genre intelligence
- Start with Elden Ring/Soulslike, BGMI/PUBG, GTA V/open-world.
- Boss encounter + attempt + phase grouping; death/respawn/retry boundaries; failed-attempt storytelling.
- Match/kill/zone/squad events; mission/exploration/story events.
- OCR adapter (null default; optional Tesseract).
- Tests with synthetic fixtures and manually labelled real footage.

### Phase 3 — highlight collections
- Multiple independent collections per source.
- Failed-attempt, boss-progression, match, story, short-form collections.
- Remove the 20 cap; support `auto` counts; dedupe/continuity; pagination.
- Portrait reframing/subject tracking improvements.

### Phase 4 — sources
- Link ingestion reuse; recorded live streams; chunked processing; recovery; timestamps.
- Live analysis from the rolling buffer where feasible.

### Phase 5 — Advanced editing (native)
- No external editor dependency. Future editing capabilities are designed as native PeakCut features or
  independently evaluated alternatives that meet the local, CPU-only and licensing requirements.

### Phase 6 — UX
- Timeline, game/genre selectors, attempts/phases, collections, resource modes, quality settings.

### Phase 7 — hardening
- Performance, RAM/CPU budgets, restart recovery, regression suite, Windows validation, docs.

---

## 12. Testing plan

- **Foundation:** schema round-trip; profile selection and fallback; timeline merge across window
  boundaries; cache freshness; resource budget enforcement; flag-off regression.
- **Genre:** boss encounter grouping, attempts, phases, deaths/retries, failed attempts followed by
  victory; kill-feed vs own-kill verification; mission/exploration/story events; racing/sports/fighting.
- **Highlights:** >20 clips; independent collections; duplicate/near-duplicate detection; context
  preservation; no filler; pagination; additional generation without re-analysis.
- **Performance:** Eco/Balanced/Performance; Eco+High; Eco+Thorough; RAM/CPU limits; memory pressure;
  interruption and restart; long videos; multiple queued jobs.
- **Regression:** existing tests/run.py, mocked social APIs, no real publishing.
- **Real footage:** manually labelled timestamps; precision/recall, false positives, timestamp accuracy,
  attempt grouping, phase accuracy, duplicate rate, context, time, peak RAM, CPU.

Tests must not download large models or publish content.

---

## 13. Risks and regression points

| Risk | Mitigation |
|---|---|
| Touching `jobs.py` breaks existing pipeline | Additive hook behind `PEAKCUT_GAMING`; run full suite |
| Removing 20 cap causes memory/CPU spikes | Configurable limits, pagination, resource manager, dedupe |
| `highlights.candidates(limit=20)` silently caps visual candidates | Change default to no cap; pass explicit limits only where needed |
| Frontend steppers hard-cap 20 | Update all stepper/input ranges and tests |
| Existing saved jobs with max_clips 5 | Preserve per-job values; default unchanged until user chooses auto |
| Job/clip API returns everything | Add pagination before enabling large collections |
| OCR false labels | Null default; confidence thresholds; evidence; manual review |
| Live ingestion assumptions | Reuse existing recorder; document supported platforms |
| Upstream conflicts | Separate branch, selective integration, regression tests |
| Data migration | JSON-only Phase 1; SQL migrations only with backup and approval |

---

## 14. Phase 1 next steps (proposed)

1. Create `studio/gaming/schema.py` with event/attempt/encounter/timeline types and JSON round-trip.
2. Create `profiles.py` + `profiles_data.py` with generic and genre profiles; select via `gameid`.
3. Create `timeline.py` with window merge, dedupe, corrections, and `gaming.json` persistence.
4. Create `resources.py` with modes, quality, semaphores and ffmpeg thread caps.
5. Create `scanner.py` over existing `vision`/`audioevents`/transcript; resumable windows.
6. Create `engine.py` with a generic analyzer and empty genre hooks.
7. Add `PEAKCUT_GAMING=1` hook in `jobs._run_job` that writes `gaming.json` after the existing visual pass;
   no change to clips or publishing.
8. Add tests; run the full suite.

**Phase 0 is complete; Phase 1 and the initial foundation are implemented on `feature/gaming-intelligence`.
See `docs/gaming/README.md` for the current implementation status, switches, API and honest limitations.**
