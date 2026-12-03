# PeakCut architecture

PeakCut is a local-first creator studio. The server is FastAPI; jobs are JSON files on disk; the database
holds accounts, creators, campaigns and post records. Everything that costs money or publishes is opt-in.

```mermaid
flowchart TB
  subgraph People
    U[Creator in the browser]
  end
  subgraph Input
    UP[Upload / drag-drop]
    LNK[YouTube, Twitch, Kick link]
    LIVE[Live recording]
  end
  subgraph Server["FastAPI server (studio/server.py)"]
    API[/api routes/]
    Q[Job queue]
    JOB[_run_job]
  end
  subgraph Media["Media and speech"]
    PROBE[media.probe / extract / load]
    ASR[transcribe.py 10-min blocks]
    WORDS[(words.json)]
  end
  subgraph Watch["Picture pass (local, new)"]
    VIS[vision.py frames and signals]
    AUD[audioevents.py transients]
    VAI[visionai.py optional one AI call]
    GID[gameid.py fusion]
    HL[highlights.py candidates]
    CACHE[(visual.json)]
  end
  subgraph Make["Make and finish"]
    RENDER[render.py ffmpeg + Pillow]
    CLIP[(clip mp4 + cover)]
    TEXT[brain.post_text metadata]
    THUMB[thumbs.py choices]
  end
  subgraph Publish["Publishing (explicit only)"]
    POST[posting.py]
    EXT[YouTube / Instagram / TikTok]
  end
  U --> API
  UP --> API
  LNK --> API
  LIVE --> API
  API --> Q --> JOB
  JOB --> PROBE
  PROBE --> ASR --> WORDS
  JOB --> VIS --> CACHE
  JOB --> AUD
  VIS --> VAI
  VIS --> GID
  WORDS --> HL
  AUD --> HL
  VAI --> HL
  GID --> HL
  HL --> RENDER
  WORDS --> RENDER
  RENDER --> CLIP
  JOB --> TEXT
  JOB --> THUMB
  CLIP --> POST --> EXT
```

## Request and job flow

```mermaid
sequenceDiagram
  participant B as Browser
  participant S as Server
  participant J as _run_job
  participant M as media
  participant V as vision + audio
  participant A as AI (optional)
  participant R as render
  B->>S: POST /api/upload (options)
  S->>S: _need_ai(visual_ok=options.visual)
  S-->>B: job id
  S->>J: queued job
  J->>M: probe, extract 16 kHz PCM
  alt speech path
    J->>M: transcript blocks
    J->>A: find_clips(words)
  end
  opt visual pass (default on)
    J->>V: sample frames, signals, events
    V-->>J: {victory, impact, combat}
    J->>V: audio transients
    opt visual_ai and AI configured
      J->>A: one bounded vision request
      A-->>J: game + labels (validated)
    end
    J->>V: fuse, score, boundaries, copy
  end
  J->>J: merge speech + visual, dedupe, clamp to range
  J->>R: render each clip
  R-->>J: mp4 + cover
  J-->>B: progress, analysis summary, clips
```

## Module map

| Area | File | Responsibility |
|---|---|---|
| Routes, auth, CSRF, throttles | `studio/server.py` | HTTP surface; `_job_or_404` ownership; upload and media routes |
| Job lifecycle | `studio/jobs.py` | `create`, `_run_job`, block loop, merge, render scheduling, `public` |
| Probing and audio | `studio/media.py` | duration/resolution, download, 16 kHz PCM, loudness, static/ad checks |
| Speech | `studio/transcribe.py`, `fetch_model.py` | sherpa-onnx blocks; language models |
| AI access | `studio/ai.py`, `brain.py` | 3 wire protocols, `call/hear/see`, retries, usage, `find_clips`, `post_text` |
| Picture signals | `studio/vision.py` | sampling, signals, event detection, frame JPEGs, cache |
| Sound events | `studio/audioevents.py` | transients and boom/impact evidence |
| One vision request | `studio/visionai.py` | bounded labels and game name, validated against measurements |
| Game identity | `studio/gameid.py` | title/HUD/creator/vision fusion, confidence, evidence |
| Candidates | `studio/highlights.py` | boundaries, score, copy, dedupe, audio fusion |
| Orchestration | `studio/gameplay.py` | cache, analysis, merging, clip candidate facade |
| Rendering | `studio/render.py` | styles, layouts, captions, ffmpeg, covers |
| Thumbnails | `studio/thumbs.py` | real frames, wide + vertical, explicit choice |
| Publishing | `studio/posting.py`, `studio/accounts.py` | only on explicit request |
| Frontend | `web/index.html` | single file, no build; dashboard, clip editor, thumbnail dialogs |

## Data on disk

```
PEAKCUT_DATA/
  peakcut.db                 accounts, creators, campaigns, posts
  users/<id>/jobs/<jid>/
    job.json                 public job state + options + clips + analysis
    words.json               transcript blocks
    visual.json              cached picture events and game (new)
    source.mp4               source while kept
    clips/*.mp4, *.jpg       rendered clips, covers, thumbnail choices
```

`jobs.public()` strips server paths, owner id, and raw AI errors before the browser sees a job.

## Security boundaries

- Session middleware covers `/api` and `/media`; only `/api/auth/*` and `/api/public` are open.
- In accounts mode every job lookup is scoped to the signed-in user. In open mode the host must be a
  real local address, so a made-up DNS name cannot reach it.
- CSRF: non-GET requests must come from the app's own origin.
- Upload limits are capped before reading; only upload endpoints accept large bodies.
- ffmpeg is always an argument list, never an interpolated shell string. Raw frame output is streamed.
- Thumbnail selection accepts only names this server generated for that job; `../` and arbitrary paths
  are rejected.
- No secret is sent to the frontend. No cloud call runs without a configured provider and the relevant
  setting. The picture pass is local and free.

## Performance envelope

Target: Ryzen 7 5700U, 23 GB RAM, integrated AMD GPU, no CUDA.

- Frames are sampled at 160×90 and 0.5–4 fps, not decoded at full resolution.
- The analyser keeps only rolling scalars and one previous frame; memory does not grow with video length.
- Vision AI sees at most 3 frames, one request, 90 s timeout, only when configured.
- Rendering is CPU ffmpeg with controlled parallelism; jobs report progress and can be cancelled.
- `visual.json` avoids re-watching the same source; audio impacts are recomputed because range changes.

## Known gaps

See `CLAUDE.md` for the authoritative list. The largest: no real-game footage benchmark, no local HUD
OCR, conservative event classes, no optional image-generation provider, and no visual pass for some
piece-mode URLs.
