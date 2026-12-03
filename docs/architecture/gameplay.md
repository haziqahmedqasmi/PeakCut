# The gameplay pass

The mission is simple: a silent boss kill must become a clip. Speech is useful evidence, never the
only evidence. This pass watches the picture and the sound on the machine, then asks at most one optional
vision question.

```mermaid
flowchart LR
  SRC[source.mp4] --> SAMPLE[160x90 RGB, 0.5-4 fps]
  SAMPLE --> SIG[per-frame signals: motion, edge, colour, bright, red, white, cut, 3x3 cells]
  SIG --> RZ[robust local/global z + moving gate]
  RZ --> EV[events: combat / impact / victory]
  SRC --> PCM[16 kHz PCM]
  PCM --> TR[transients: crest + high-frequency prominence]
  TR --> AE[sound events]
  EV --> FUSE[fusion + evidence]
  AE --> FUSE
  EV --> TOP[top 3 moments]
  TOP --> VAI{visual_ai and AI ready?}
  VAI -- yes --> ONE[one bounded vision call]
  ONE --> VAL[validate confidence, distance, known game]
  VAI -- no --> SKIP[keep measured labels]
  VAL --> FUSE
  SKIP --> FUSE
  FUSE --> GAME[gameid fusion]
  FUSE --> HL[highlights: boundaries, score, copy, dedupe]
  GAME --> HL
  HL --> CAND[clip candidates]
```

## Why the signals are shaped this way

- `motion`, `edge`, `colour`, `bright`, `red`, `white`, and a 16-bin gray-histogram `cut` are cheap and
  robust across engines. They do not need a model, a GPU, or a network.
- The frame is divided into 3×3 cells. A HUD corner that flickers must not become a moment. An event
  needs the moving gate: at least 3 moving cells, or the centre cell moving. This is why a static menu
  with a pulsing corner stays quiet.
- `_local_z` compares each value with a rolling median and MAD, with an absolute floor, so a perfectly
  still video cannot manufacture enormous z-scores. `_global_z` is blended in to keep a genuinely busy
  video from being flattened.
- `_rolling_median` pads with `reflect`, not `edge`. Repeating frame 0 had produced a false event at the
  start and merged a results screen into a long burst; the reflect fix removed both.
- A "flash" needs absolute white area ≥3% or red ≥1.5, not only a bright z-score.
- `_victory_after` looks 0.5–16 s after a burst for a quiet, detailed screen (results / victory / mission
  complete). That is what distinguishes a win from ordinary combat, and it is reported as evidence.

## Event model

| Kind | How it is recognised | Typical evidence |
|---|---|---|
| `impact` | short burst, flash/red or a single sharp sound | bright flash, red area, sharp sound |
| `victory` | burst followed by a quiet detailed results screen | quiet results screen, on-screen text changed |
| `combat` | sustained action that passes the moving gate | sustained action, scene cut, HUD change |

Events carry `start`, `end`, `peak`, `score` (40–96), `evidence`, and sometimes `audio`. A sound event
near a picture event is attached; a sound far from one can become a sound-only candidate (up to 8).

Scores are raised for sound (+6), HUD change (+3), victory (+8), impact (+4), specific labels (+5), and a
known game (+2), then clamped 40–98. A silent victory can outrank a weak talking moment; this is tested.

## Clip boundaries and copy

`highlights._window` uses a lead and tail (4–9 s) and a target of `min(max_len, max(min_len, event + lead
+ tail))`. A long fight is centred on its peak; a moment at the end is clamped and still kept long
enough. `choose` drops a candidate that overlaps a kept one by more than roughly a third, and also drops
candidates overlapping speech picks in the current block.

Copy is grounded in evidence. A generic burst never claims a boss; a victory can say so. Game names and
tags are added only when the game was identified with evidence. A visual clip with no speech in its range
turns captions off; if people talk over it, captions stay on.

## Game identity

```mermaid
flowchart TB
  P[game typed for this video] -->|1.00| D{decide}
  C[creator setting] -->|0.99| D
  T[title / filename] -->|0.80| D
  V[vision AI answer] -->|max 0.85| D
  H[HUD hints] -->|max 0.85| D
  D --> N[name + confidence]
  D --> E[evidence list]
  D -->|disagreement| W[both said, 0.10 deducted]
  D -->|nothing| U[unknown, not invented]
  G[GTA version evidence] --> D
```

A game typed for the video wins over every guess and is marked `source: "video"` with confidence 1.0.
It may be a name PeakCut does not know yet: titles and a sanitised tag still come from it. The same
free-text rule applies to the later "fix the game" action, so an indie title typed at upload can also
be corrected by hand.

`gameid.known` accepts only names in `studio/games.py`; an invented model answer is ignored. Versionless
"Grand Theft Auto" stays versionless unless title/HUD/vision evidence names a version. `same` handles
short names (BGMI vs PUBG Mobile are not merged blindly; see tests).

## Caching

`visual.json` stores picture events and the game result, and is reused when it is newer than the source.
Sound events are recomputed because they depend on the selected range. The cache lives in the job folder;
no global cache and no cross-user access.

## What this pass deliberately does not do

- It does not run full object detection, OCR, or a neural action model. Those are future work.
- It does not read HUD text locally. HUD hints are a hook for future OCR and for validated vision output.
- It does not name a game from a guess. Unknown is a valid, visible answer.
- It does not send every frame to a cloud. At most three frames, one request, and only if configured.
- It does not make a clip when nothing strong was found; the job says so in plain words.
