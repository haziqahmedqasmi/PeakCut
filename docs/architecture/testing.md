# Testing status

Run:

```bash
./.venv/Scripts/python.exe tests/run.py
```

The suite starts a throwaway server, runs plain scripts, and prints `PASS`/`FAIL` lines. It is green as
of 2026-12-03.

## New tests and what they actually prove

| Test | Fixture | Proves |
|---|---|---|
| `tests/test_vision.py` | synthetic 40 s 160×90 video with HUD flicker, bursts, flash, results screen; synthetic PCM | signals, events, the moving gate, flash thresholds, victory after a burst, no boss claim from a generic burst, boundaries, no captions, tags, sharp-sound transients, silence produces no impacts |
| `tests/test_gameid.py` | strings and small evidence dicts | title/creator/HUD/vision precedence, BGMI vs PUBG, Sekiro, GTA V/VI, versionless GTA, disagreement, unknown, short names, new game names |
| `tests/test_highlights.py` | event dicts | lead/tail boundaries, min/max length, end clamp, long-fight centring, dedupe, existing overlap, victory rank, audio fusion, sound-only candidates |
| `tests/test_visionai.py` | mocked AI answers + fake frame JPEGs | frame count, title treated as data, game validation, evidence, confident label applied, weak/far labels dropped, measured score/boundaries preserved, token count, nonsense ignored, no-AI path |
| `tests/test_gameplay.py` | synthetic 40 s video + PCM | analysis, game from title, victory summary, candidates, cache reuse, range filtering, sound-only evidence |
| `tests/test_silent_clips.py` | synthetic 40 s video, real `_run_job`, mocked transcription/rendering | the real pipeline makes visual clips with no words, no captions, no speech picker call; analysis exposed; speech + visual merge without duplicate coverage |
| `tests/test_thumbs.py` | synthetic 12 s video | 3+ real thumbnails, wide and vertical, heading text, strongest moment first, explicit save, path rejection, undo |
| `tests/test_game_route.py` | job + signed-in client | manual game correction wins, canonical name, marked manual, unknown names accepted, clearing allowed |

The existing suite (permissions, limits, queue, uploads, captions, live recording, publishing, upgrades,
security and more) still passes. Two tests now patch the model-readiness check because this machine has
no speech model in the throwaway data folder; that is a test isolation fix, not a product change.

## Manual end-to-end smoke (not part of the suite)

On 2026-12-03 an 18 s, 320×180 synthetic silent video (action 6–10 s, results screen 12–16 s) was run
through `jobs._run_job` with the **real** renderer, `visual_ai=False`, and no AI answer. Result: job
`done`, one visual clip, 2.0–17.25 s, captions off, `clip01.mp4` written (4.7 MB) and readable by
ffmpeg. This proves the picture pass reaches a real rendered file; it is not a real-game accuracy test.

## What is **not** proven

- **Real-game accuracy.** No real PUBG/BGMI, Sekiro, Black Myth: Wukong, Phantom Blade Zero, GTA V/VI
  footage has been benchmarked. Synthetic fixtures cannot establish precision, recall, or timestamp
  accuracy on real gameplay. Do not claim accuracy numbers.
- **HUD OCR.** Nothing reads HUD text from pixels yet. Game ID from the screen relies on the optional
  vision AI; local OCR is future work.
- **Game-specific detectors.** The measured classes are victory/impact/combat. Kill feeds, boss phases,
  posture breaks, deathblows, parries, police chases and stunts are future detectors.
- **Long real videos.** The synthetic tests are 12–40 s. Runtime, memory, cancellation and cost on an
  hour-long 1080p stream are not measured in this suite.
- **Files without an audio stream.** `media.probe` still rejects them; tests add a silent AAC track.
- **Some URL piece-mode videos.** The picture pass needs a local whole source; this path is skipped.
- **Optional image generation.** Not implemented; thumbnails are frames plus text.

## How to add a real-footage benchmark later

1. Keep the synthetic tests as plumbing tests.
2. Add a `tests/fixtures/real/` folder that is not committed (large, copyrighted) with a manifest of
   game, event, expected start/end and a tolerance.
3. Write a benchmark script that calls `gameplay.analyze` on each fixture and reports precision, recall,
   timestamp error, false positives per minute, wall time, peak RAM and CPU.
4. Record expected/actual in a table checked against the manifest; never overwrite the manifest with
   observed output. Mark unrun fixtures as pending, not passed.
