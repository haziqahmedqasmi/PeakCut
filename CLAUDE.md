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

## Related docs

- `docs/architecture/overview.md` — system and data-flow diagrams.
- `docs/architecture/gameplay.md` — the visual pipeline and event model in detail.
- `docs/architecture/decisions.md` — why the important choices were made.
- `docs/architecture/testing.md` — what is tested, with what fixtures, and what is not.
