# PeakCut — instructions for future sessions

PeakCut turns long videos and live recordings into short clips. It runs on the owner's own computer
(FastAPI + SQLite/PostgreSQL + ffmpeg) and publishes only when the person explicitly asks.

This file is the entry point. Read it first, then `docs/architecture/` before changing the pipeline.
`CLAUDE.md` is project memory, not a product page.

## Branch and safety rules

- Work on `dev`. **Never modify `main` directly. Never merge `dev` into `main`. Never force-push or
  rewrite history. Never delete branches.**
- Preserve uncommitted user changes. Do not run destructive git commands.
- Never commit secrets, `.env` files, API keys, tokens or credentials. Never put a key in frontend code.
- Never publish, schedule or upload a video, or replace a platform thumbnail, without explicit
  authorization from the person using the app.
- Never delete source recordings, databases, generated clips or other project data. Never overwrite an
  important user file without preserving its contents.
- Do not touch the separate ClipForge or AVERIQ projects.
- If something cannot be done because of permissions or missing input, say so; do not fake success.

## Run and test

```bash
# from the repo root, Windows PowerShell
./.venv/Scripts/python.exe -m studio.server        # http://127.0.0.1:8765
./.venv/Scripts/python.exe tests/run.py            # full suite, throwaway data folder
```

- ffmpeg/ffprobe: `studio/tools.py` finds `ROOT/ffmpeg/bin`, `ROOT/bin`, `ROOT`, then winget/choco/scoop.
  A local static build may live in `ffmpeg/`; it is 200+ MB and is in `.gitignore`, never commit it.
- `tests/run.py` prepends `ROOT/ffmpeg/bin` to `PATH` and sets `PYTHONIOENCODING=utf-8`, so tests that
  print Hindi/Urdu and tests that call `ffmpeg` directly work on a fresh Windows machine.
- Most tests are plain scripts with `PASS`/`FAIL` lines and an `ALL PASSED` exit code.
- Tests that need a signed-in dashboard set `PEAKCUT_ACCOUNTS=1`. Standalone tests that call
  `live.start_session` or the ASR worker patch the speech-model readiness check; do not download the
  480 MB model just to run them.
- The suite is green as of 2026-12-03: 72 test entries, including the new vision/gameplay/thumbnail tests.

## The pipeline (where to look)

1. **Input** — upload, YouTube/Twitch/Kick link, or live recording. `studio/server.py` routes,
   `studio/jobs.py::_run_job` drives a job, `studio/media.py` probes/downloads/extracts audio.
2. **Speech (optional)** — 16 kHz mono int16, 10-minute blocks, sherpa-onnx in `studio/transcribe.py`,
   blocks stored in `words.json`. `brain.find_clips` asks the configured AI to pick moments from words.
3. **Picture (new, always useful for gaming)** — `studio/gameplay.py::analyze`:
   - `studio/vision.py` samples 160×90 RGB frames at an adaptive fps (0.5–4) and measures motion, edge,
     colour, brightness, red/white area, histogram cuts, and a 3×3 grid. Frames are measured as they
     arrive; only numbers are kept, so memory does not grow with clip length.
   - `_local_z` / `_global_z` robust scoring, a "moving" gate (cells or centre), absolute flash area
     requirements, and `_victory_after` (quiet detailed screen after a burst) produce `victory`, `impact`
     or `combat` events with evidence and 40–96 scores.
   - `studio/audioevents.py` finds sharp transients in PCM (crest/high-frequency prominence), not just loudness.
   - `studio/visionai.py` is one optional, bounded AI vision call over up to 3 frames. It may name the
     game and label events, but only with confidence ≥ 0.55 and within 4 s of a measured event; measured
     scores and boundaries never change. Failure is silent.
   - `studio/gameid.py` fuses a game typed for this video > creator setting > title > vision > HUD hints,
     keeps evidence, reports versionless GTA when there is no version evidence, and never invents a game.
     A typed game may be one PeakCut does not know yet; it still names the clip and becomes a tag.
   - `studio/highlights.py` turns events into 15–60 s candidates (default target within limits), keeps
     event context, dedupes by overlap, adds sound-only moments, and writes honest copy/tags.
   - Analysis is cached per job in `visual.json` (invalidated when the source is newer).
4. **Merge** — visual candidates are merged with AI speech picks. A visual clip defaults to `captions=False`
   when it is silent, but captions come back when words overlap it; `render_one` skips the `NoSpeech`
   listening gate only for a visual clip that has no spoken words in range. Speech picking is never
   replaced; the two lists are deduped.
5. **Render** — `studio/render.py` (ffmpeg + Pillow) makes 9:16 / 16:9 / 1:1, styles, layouts, captions,
   facecam/gameplay/podcast layouts, cover frames.
6. **Text and thumbnails** — post text from `brain.post_text`; `studio/thumbs.py` builds real-frame
   thumbnail choices in wide (1280×720) and vertical (720×1280) shapes. The person must pick one;
   nothing is published.
7. **Publishing** — `studio/posting.py`. Only an explicit user action schedules/posts. Do not weaken this.

## Important gates and how they were made visual-aware

- `media.probe` still rejects a file with no audio stream. Synthetic tests always include a silent AAC
  track. Allowing no-audio files is a known future change.
- `_run_job` only skips blocks with fewer than 8 words for **speech** selection; it still watches the
  picture. A visual-only job needs no AI key (`server._need_ai(visual_ok=True)`); links and live
  recording still require AI.
- A visual-only job with no strong moment ends with a clear stage message instead of pretending.
- `DEFAULTS["max_clips"]` is now 5 (was 6). Existing saved jobs keep their own values.

## New frontend pieces (single file: `web/index.html`, no build)

- Add bar: "Watch the picture" (`o_visual`) and "Let the AI name the game" (`o_visual_ai`) options,
  plus an always-visible optional **Game** field (`o_game`) for when detection is wrong or unavailable;
  `jobOptions()` sends them. A typed game wins over every detected sign and drives titles, tags and post text.
- Job card shows `analysis.summary`, game name and confidence.
- Clip editor has a Thumbnail section; `POST /api/jobs/{jid}/thumbs` makes choices,
  `PUT /api/jobs/{jid}/clips/{cid}/thumb` saves an explicit choice, `PUT /api/jobs/{jid}/thumb` saves
  the long-video choice. `#thumbdlg` is the long-video studio. A chosen thumbnail is only a display
  cover; it never touches a platform.
- Run a syntax check after editing: extract inline scripts and `node --check`.

## Security invariants to preserve

- All `/api` and `/media` routes require a session except `/api/auth/*` and `/api/public`.
- `_job_or_404` scopes jobs to the signed-in user. New thumbnail routes use it.
- Thumbnail choices are validated against the file list made for that video; no client path is trusted.
- No shell string interpolation for ffmpeg; use argument lists. `studio/vision.py` streams raw frames.
- Analysis and thumbnails write only inside the job directory. No cloud call is made unless the person
  configured an AI and left `visual_ai` on; the picture pass itself is local.
- No paid service is used silently. Do not add one that runs without an explicit setting.
- Preserve originals and generated clips; do not add destructive cleanup.

## Honest status and limitations (as of 2026-12-03)

- **Tests are synthetic.** The vision/audio/game-ID tests use generated frames and tones. They prove
  plumbing, boundaries, dedupe, caching and failure handling — **not** accuracy on real PUBG/BGMI,
  Sekiro, Black Myth, Phantom Blade or GTA footage. Real-footage evaluation is pending.
- There is **no local OCR** yet. "HUD text" hints exist in `gameid` but nothing reads HUD text from a
  frame; game ID from the picture comes from the optional vision AI. Full HUD OCR is future work.
- Event vocabulary is deliberately conservative: `victory`, `impact`, `combat` from picture + sound.
  Game-specific names in copy/tags do not imply game-specific detectors beyond the victory/results
  screen handling. Do not claim more.
- The vision AI call is one optional request with a 90 s timeout; it is off if no AI is set up.
- A short URL video gets a 5 s grace period for its background download; if it is not ready, that pass
  uses the words only instead of holding up the job.
- Thumbnails are deterministic frames + Pillow text. Optional paid image generation is not implemented.
- URL piece-mode long videos may not have a local whole source at analysis time, so the picture pass is
  skipped there. Uploaded files and downloaded single-file videos are watched.- Files with no audio stream are still refused at probe time.
- Multilingual captions and post text still follow the existing speech pipeline; visual clips
  intentionally have no captions.

## Next work, in order

1. Real-footage benchmarks for each supported game, with expected/actual event tables; keep synthetic
   tests as plumbing tests.
2. HUD OCR and region configuration, then feed `gameid` HUD evidence.
3. Per-game event templates (kill feed, boss phases, parries, stunts) with confidence and miss tests.
4. Visual-aware metadata/platform variants and optional image generation behind explicit settings.
5. Long-video thumbnail UI polish and version history; provider cost/usage refinement.

## Gaming intelligence (on by default on this build)

- Branch `feature/gaming-intelligence` adds `studio/gaming/` and `docs/gaming/`. `PEAKCUT_GAMING` now defaults
  to `1` on this build; set it to `0` for the plain pipeline. When off, existing behaviour is unchanged.
- It writes `gaming.json` beside `visual.json`: events, attempts, encounters, windows, corrections.
  It never changes clip rendering or publishing by itself.
- `studio/signalintel.py` adds measured picture clues from the existing numbers: `screen_fade`,
  `near_death` (lasting red tint) and `dialogue` (mostly-talking, low-motion). They are evidence, never
  labels. The soulslike analyzer uses screen fades only as a *measured fallback* to group attempts into a
  low-confidence "Boss encounter (review)" when no OCR/vision labels exist.
- **Full Encounter output type**: `jobs.add_long` + `render.render_full` render a whole encounter as a
  separate wide (1920x1080, source aspect preserved, letterboxed, never cropped) video, not clamped to
  the Shorts `max_len`. Shorts stay vertical and independent. Supported encounters are rendered
  **automatically** at job completion (`PEAKCUT_AUTO_FULL_ENCOUNTER`, cap `PEAKCUT_MAX_AUTO_ENCOUNTERS`,
  min support `PEAKCUT_AUTO_ENCOUNTER_MIN_SUPPORT`); the "Full video" button re-renders one. Endpoint:
  `POST /api/jobs/{jid}/gaming/encounters/{eid}/render`.
- **Bounded encounter grouping** (`studio/gaming/encounters.py`, `GROUP_VERSION`): fight segments merge
  into bounded encounters; a victory starts a new one only after a **structural** break (a loading
  screen, or a gap > 120 s) — a cutscene pause inside a minute belongs to the same fight, so one boss
  is no longer cut in half — and a max span prevents one whole-recording blob. A longer phase-transition
  cinematic (up to 180 s) bridges only with **two** measured victory/cinematic cards and a spoken line,
  which is how the real 139 s Zui Shang phase pause stays one Full Encounter without merging two
  different bosses. Attempts come from
  labels, screen fades, or a loading screen between resumed segments; a quiet minute inside a fight is
  a pause, not a death. The introduction (talking, a cinematic card) and the aftermath are gathered in
  (`_extend`), bounded by the transcript, the picture read and the neighbour, never across a loading
  screen. `signalintel.digest` keeps a small storable read of the picture in `gaming.json` so a later
  run still sees load screens. `auto_select` prefers encounters containing a real hit, so a map stretch
  does not take a render slot from a boss fight. Versioned rebuild replaces old timelines on the next
  run. Uncertain encounters are kept and flagged.
- **Shorts ranking** (`highlights.candidates/_score/_event_window`): evidence-based, tuned on real
  10-min/80-min Phantom Blade Zero tests. Fight context = inside/within 8 s (`CONTEXT_GAP`) of a
  **sound-backed** cluster; HUD-only = menu. Measured `victory` needs sound on the event itself (label
  `boss_victory` untouched); scene-cut-only rejected; soundless `impact`/`combat` kept only inside a
  picture-only fight (≥3 impacts) or when bridged (≤10 s, distinct moments only) into a
  fight/discovery/dialogue; brief isolated swings in a silent recording rejected, sustained silent
  bursts kept; repetitive weak traversal within 20 s deduplicated. **Isolated blips** (brief activity
  whose only company is an overlapping twin, no other activity within 8 s) are transitions/cinematics,
  not highlights — verified on the real false positive. Lone brief events are centred (floor 5 s), not
  padded to `min_len` with filler; events with context still meet `min_len`. A source with no sound
  evidence falls back to picture evidence (silent gameplay works). Full Encounter coverage is
  unaffected.
- **Footsteps vs combat** (`audioevents.CRISP_FLOOR = loud x fast-change`, fitted on the real 80-min
  recording): quiet dull transients (footsteps, menu whooshes, wind) are flagged `movement` — they stay
  on a picture event as motion evidence, never become an audio-only Short, and never earn "deep boom".
  `highlights.CRISP_FLOOR = 0.045` is the higher bar for sound standing in for missing picture context.
  A **still screen** (`vision` `quiet` flag, motion median < 3) is not action: context for a fight is
  built only from moments that could stand on their own, so a quiet map burst cannot vouch for its
  siblings. A measured `victory` also needs fight context (activity ≤30 s in front, or a sound-backed
  cluster beside it, or its own picture-only fight) or it is a menu/cutscene card.
- **Dialogue/shorts**: `highlights.snap_to_speech` moves Short edges onto word/sentence boundaries when
  speech overlaps (sentence start within 3 s); silent clips are never stretched into later talking.
- **Titles and pronouns** (`studio/voice.py`, `studio/titles.py`): the title model only ever reads
  words, so before a pronoun may stand the clip's own audio is estimated (pitch over voiced frames — an
  *acoustic presentation*, never an identity or a claim about anyone's gender). No estimate, an unsure
  one, or two voices in one clip → neutral wording; a confident voice keeps a pronoun that agrees and
  neutralises one that disagrees, and is **never flipped to the other gender**. Local copy templates and
  the prompt rules are neutral by default. English only; another language is left as written.
- Profiles are data (`gaming/profiles_data.py`); analyzers are conservative and only act on explicit
  labels/evidence. Do not claim real-footage accuracy from synthetic tests.
- OCR is optional (`PEAKCUT_OCR=1`, Tesseract). No external video editor is a dependency.
- The old 20-clip cap is removed: the job default is now `max_clips=0` (auto); `PEAKCUT_MAX_CLIPS` is a
  configurable safety ceiling (0 = none). Existing saved jobs keep their own values. Long YouTube links
  are downloaded whole for the picture pass when watching is on (`PEAKCUT_DOWNLOAD_WHOLE_VISUAL`).
- Full-length renders get a scaled wall-clock budget (`PEAKCUT_LONG_RENDER_FACTOR`, minutes per minute).
- Vision AI state is reported honestly in `gaming.status()["vision"]`; image support is never assumed.
- Tests: `tests/test_gaming_foundation.py`, `tests/test_full_encounter.py`,
  `tests/test_encounter_grouping.py`, `tests/test_highlight_ranking.py` and
  `tests/test_gaming_phase2.py`, registered in `tests/run.py`.
- Read `docs/gaming/README.md` and `docs/gaming/phase-0-audit.md` before extending the engine.

## Related docs

- `docs/architecture/overview.md` — system and data-flow diagrams.
- `docs/architecture/gameplay.md` — the visual pipeline and event model in detail.
- `docs/architecture/decisions.md` — why the important choices were made.
- `docs/architecture/testing.md` — what is tested, with what fixtures, and what is not.
