# Gaming intelligence

This is the additive gaming layer. It reads the events the existing picture/sound pass already found,
adds game/genre understanding, attempts and encounters, and writes a per-job `gaming.json`. It never
changes the existing clip list, rendering or publishing on its own.

## Status (honest)

**Implemented and tested (synthetic/plumbing):**

- `gaming.json` persistent timeline per job, with evidence, confidence, source and corrections.
- Game/genre profile selection: explicit genre → exact game → title → generic.
- Genre analyzers for soulslike, battle royale, open world, shooter, racing, sports, fighting,
  survival/horror, and a generic fallback.
- Boss encounter/attempt/phase grouping only when death/respawn/boss evidence exists; no invented
  attempt counts.
- Battle-royale match grouping; a generic kill-feed line is **not** promoted to the player's kill.
- Open-world/story context lead/tail; slow motion alone is not a highlight.
- Long-video window scanner over the existing sampled signals (overlapping windows, shifted timestamps,
  dedupe).
- Optional OCR adapter (Tesseract via subprocess) and HUD phrase rules. **OCR is off and has no
  installed backend by default.**
- Resource policy: Eco / Balanced / Performance budgets and independent Standard / High / Thorough
  analysis quality.
- Hard 20-clip cap removed from the job, creator/campaign rules and visual candidate generator. A target
  of `0` means auto; the configurable ceiling is a safety bound, not the old 20.
- Pagination endpoints for jobs and clips.
- Gaming API: timeline/collections/corrections and profile lists.
- An explicit collection → renderer path: `POST /api/jobs/{jid}/gaming/collections/{name}` queues
  clips from one collection through the existing renderer. It never publishes and marks the clips
  `asked` so auto-post does not treat them as newly found moments.
- A small UI: genre selector on the add bar and a "Gaming timeline" dialog on a finished job with
  events, attempts, encounters, collections and a "Make clips" action per collection.
- **Measured picture clues** (`studio/signalintel.py`): honest, evidence-stamped events the existing
  numbers already support — a screen fading to black (`screen_fade`), a lasting red damage/low-health
  tint (`near_death`), a quiet stretch that is mostly speech (`dialogue`). They are never labels.
- **Soulslike measured fallback**: with no OCR/vision labels at all, sustained fights separated by
  screen fades and ending in a measured results screen are grouped into a clearly-flagged
  "Boss encounter (review)" with low confidence — the boundaries are left whole for the user to confirm.
- **Full Encounter output type**: an encounter can be rendered whole — chronological, all attempts and
  retries kept, never clamped to the Shorts `max_len`, always 16:9 landscape with the source's own
  aspect ratio and audio preserved. Supported encounters are made **automatically** at the end of a
  job (`PEAKCUT_AUTO_FULL_ENCOUNTER`, capped by `PEAKCUT_MAX_AUTO_ENCOUNTERS`); the "Full video"
  button re-renders one. Render entry: `POST /api/jobs/{jid}/gaming/encounters/{eid}/render`.
- **Bounded encounter grouping** (`studio/gaming/encounters.py`): activity is grouped into fight
  segments, segments into encounters only while they stay close; a victory starts a new encounter only
  when something *structural* follows it — a loading screen, or a gap too long to be the same fight —
  so a cutscene pause or a slow results screen inside a minute no longer cuts one boss in half (that is
  what split the real 80-minute recording's final fight into two videos), while separate bosses still
  get separate videos. A max span prevents one whole-recording blob (40 min now, so a genuine 33-minute
  boss fight is allowed). A longer pause is bridged only on **positive evidence** that the same fight
  continues: continuous dialogue through the pause, or a sparse spoken line with a victory-like/
  cinematic screen between two phases. A **single** victory card only bridges a short pause; a longer
  measured phase-transition cinematic (the real 139 s pause, up to 180 s) is bridged only when **two**
  victory/cinematic cards and a spoken line sit in it, so a boss that "falls" twice while the same
  fight continues stays one encounter. There is no bridge across a loading screen, no bridge when a new
  `boss_intro` sits in the pause, and no bridge on silence or on dense talk around a victory card (that
  is a results screen). Attempts come from labelled deaths/respawns, or from a **single** screen fade
  with the fight resuming afterwards; a cluster of fades, a fade just after a victory card, or any fade
  after the fight's final victory is a cutscene/phase transition, not a death. Only when neither deaths
  nor fades exist does a loading screen between resumed fight segments create an attempt; a quiet minute
  inside one fight is a pause. The final win is chosen as the last victory with fight activity in front
  of it (a results card inside the ending cutscene is not the win). Each encounter stores start/end,
  attempt ids, phases, confidence, support, method and evidence; uncertain ones are kept and flagged
  `needs_review`. Grouping is versioned (`GROUP_VERSION = 5`) and rebuilt when the logic changes, so
  older timelines are replaced on the next run.
- **Introduction and aftermath** (`encounters._extend`): the first fight's lead-in (somebody talking, a
  cinematic card) and the last one's aftermath are gathered into the encounter, bounded by the
  transcript, the picture read and the neighbouring encounter, and never across a loading screen or
  ordinary travel. When the fight already carries measured activity after its victory (a victory
  animation, or the aftermath itself), that last measured beat is the end — the walk does not stretch
  into the results screen that follows. A Full Encounter therefore starts before the boss's first swing
  when the story is there, and does not swallow the walk across the map further back.
- **Picture read kept beside the job** (`signalintel.digest`, stored as `gaming.json → signal`): how
  dark, still and edgy each 10 s was, written once when the numbers are in hand and kept, so a later
  run (or a cache with no signals left) can still tell a loading screen from a pause instead of
  guessing. `gaming.status()` reports it as `picture_read`.
- **Dialogue boundaries**: Shorts move their edges onto word/sentence boundaries when words overlap
  them (`highlights.snap_to_speech`), so a conversation is not cut mid-word or mid-sentence; a start
  moves to the sentence start when it is within 3 s. Silent clips are never stretched into later talk.
- **Evidence-based Shorts ranking** (`highlights.candidates`), tuned on the real 10-minute and
  80-minute Phantom Blade Zero tests. A fight "context" means being **inside, or within 8 s of, a
  sound-backed cluster** (`CONTEXT_GAP`); a HUD-only sequence is a menu, and a soundless action event
  22–25 s from any sound (empty walking, random sword testing) is not combat. Rules: a measured
  `victory` is a Short only when the victory event itself carries sound (a menu results screen is not
  a victory, even next to a fight; label `boss_victory` is untouched); scene-cut-only events with no
  sound/fight are rejected; a weak soundless `impact`/`combat` is kept only inside a picture-only fight
  (a cluster of ≥3 impacts — quiet combat with enough visual evidence) or when it leads into a real
  fight/discovery/dialogue within 10 s (bridge). Brief isolated swings in a silent recording are
  rejected; sustained silent bursts are kept. Repetitive weak traversal within 20 s is deduplicated.
  For a recording with **no sound evidence at all**, picture evidence (HUD/flash/impact) is used
  instead, so silent gameplay still works. Sound-backed hits, real victories, deaths, near-deaths,
  discoveries and dialogue rank highly. The Full Encounter still covers every moment.
- **Event-aware durations**: a Short's length follows its event and the fight cluster it sits in
  (roughly 15–25 s for a hit, 30–60 s for sustained combat, finishing action + aftermath for a
  victory), capped by `max_len`; it is no longer a fixed 15 s. A **lone brief event** (a hit whose
  cluster is a single moment) is **centred on the event** with a small lead/tail and may be as short as
  `MIN_CLIP_SECONDS` (5 s) rather than being padded to `min_len` with unrelated walking. Clips with
  surrounding context still meet `min_len`.
- **Isolated blips are transitions/cinematics, not highlights**: a brief (<4 s) activity event whose
  only "company" is an **overlapping twin** (a picture event and its sound twin = one moment) and with
  no other activity within 8 s is a scene transition/cinematic (verified on the real false positive: a
  2 s flash + HUD text + cinematic boom padded to 15 s of walking). A genuine lone hit keeps a picture
  flash and no transition markers; an ambient/cinematic boom has no picture flash.
- **Footsteps are movement, not combat** (`audioevents`): a sharp sound is classified by its absolute
  loudness and how fast it changes (`loud x high`, `CRISP_FLOOR`), measured against the real
  80-minute recording — menu whooshes, map sounds and footsteps land at ≤0.015, real weapon hits at
  0.04–0.06. A movement sound stays on a picture event as motion evidence (so a footstep inside a real
  fight is still part of it) but never becomes a Short of its own (`highlights.add_audio_only` skips
  it), never earns the words "deep boom", and never counts as the sound that justifies an otherwise
  contextless flash. `highlights.CRISP_FLOOR` (0.045) is the higher bar for sound standing in for
  missing picture context.
- **Still screens are not action** (`vision` records a per-event `quiet` flag from the measured
  motion): a map being panned, a menu or a loading card can flash and change its text while the
  picture never fights back. Context for a fight is built only from moments that could stand on their
  own, so a quiet member of a cluster cannot vouch for its siblings, and a still screen with no real
  hit near it makes no Short.
- **A victory has to sit in a fight**: a measured `victory` with sound still needs activity in front of
  it (30 s), another sound-backed cluster beside it, or a picture-only fight of its own. The real menu
  card at 4768 s and the cutscene card at 4340 s are gone; the sound-backed win at 1538 s and the one
  inside a fight at 4275 s stay.
- **Full Encounter selection prefers real hits** (`encounters.auto_select`): when the recording has
  weapon-grade sound somewhere, only encounters that contain one are rendered automatically, so a
  stretch of map never takes one of the `PEAKCUT_MAX_AUTO_ENCOUNTERS` slots from a boss fight. A
  silent game (no sound-backed encounter at all) falls back to the structural score as before.
- **Titles never guess a pronoun** (`studio/voice.py`, `studio/titles.py`): the title model reads a
  transcript, so before a pronoun is allowed to stand the clip's own audio is estimated (pitch over the
  voiced frames — an *acoustic presentation*, not an identity, and never a claim about a person's
  gender). No estimate, an unsure one, or two voices in one clip → the wording goes neutral ("they",
  a role, or reworded). A confident voice keeps a pronoun that agrees and neutralises one that
  disagrees; it is **never flipped to the other gender**, because the referent is not verified. The
  local copy templates and the prompt rules are neutral by default. English only: another language is
  left exactly as written.

**Experimental / not yet validated on real footage:**

- Accuracy of every genre analyzer. The label-driven ones still need OCR/vision labels; the soulslike
  measured fallback is a structure heuristic and is always flagged for review.
- OCR phrase rules and HUD regions. No real HUD benchmark has been run.
- Attempt/phase grouping on real Soulslike footage.
- Live-recording ingestion into the gaming timeline (the existing recorder is reused; live jobs do not
  yet call the gaming engine).
- Advanced editing beyond the existing cuts, captions and layouts. No external video editor is a
  dependency; future editing work is native PeakCut functionality or an independently evaluated
  alternative.

**Known limits after the phase-2 pass (replayed on the real 80-minute Phantom Blade Zero job):**

- The picture pass still cannot read a screen. A map being *panned* looks like motion, so a map browse
  can survive as a cluster if it also carries flashes; OCR or a vision model is what would settle it.
  What is fixed is the still part of it (a static map/menu no longer vouches for the burst next to it)
  and everything downstream of it in the Short list.
- A Full Encounter whose structure is only pauses and flashes (the travel stretches) is still produced
  and still flagged `needs_review`; it is simply no longer *rendered automatically* in front of a fight
  that has a real hit in it.
- The voice estimate is pitch only, from one clip's own audio, with no diarization and no coreference:
  it cannot say who is speaking or who a pronoun refers to. That is why the policy only ever *removes*
  a pronoun. Gendered wording is possible only where the transcript itself makes it unmistakable (the
  prompt's rule), never from the audio estimate alone.
- The audio thresholds (`CRISP_FLOOR` in `audioevents` and `highlights`) were measured on this one
  recording. They are documented with the numbers they were fitted to, and they need a second recording
  before being called validated.

Do not describe a game profile as "supported" because a row exists. A profile is **data**; support means
tested on representative footage.

## Switches

| Variable | Default | Meaning |
|---|---|---|
| `PEAKCUT_GAMING` | `1` on this build | The additive gaming pass and API. Set `0` for the plain pipeline. |
| `PEAKCUT_PROCESSING_MODE` | `balanced` | `eco`, `balanced`, `performance`. |
| `PEAKCUT_ANALYSIS_QUALITY` | `standard` | `standard`, `high`, `thorough`; independent of mode. |
| `PEAKCUT_OCR` | `0` | Use Tesseract for a few event frames when it is installed. |
| `PEAKCUT_MAX_CLIPS` | `500` | Safety ceiling for a requested clip target; `0` means no ceiling. |
| `PEAKCUT_DOWNLOAD_WHOLE_VISUAL` | `1` | `0`: long YouTube links are not downloaded whole for the picture pass. |
| `PEAKCUT_LONG_RENDER_FACTOR` | `4` | Minutes of wall-clock budget per minute of a full-length encounter render. |
| `PEAKCUT_AUTO_FULL_ENCOUNTER` | `1` | Render supported encounters automatically as Full Encounter videos. |
| `PEAKCUT_MAX_AUTO_ENCOUNTERS` | `4` | At most this many automatic Full Encounter videos per job. |
| `PEAKCUT_AUTO_ENCOUNTER_MIN_SUPPORT` | `0.5` | 0–1 structure score an encounter needs before it is rendered without asking. |

The 20-clip cap is gone. The normal job default is now `max_clips=0` (auto): as many unique strong
moments as the video supports, bounded only by the configurable ceiling and per-block quotas. Positive
values are a target, not an arbitrary lifetime cap. Duplicate/overlap checks and the resource policy
still apply.

## API

- `GET /api/jobs/{jid}/gaming` — timeline, summary, collections, resource/OCR/vision status.
- `PUT /api/jobs/{jid}/gaming/correct` — `{id, field, value}` for an event/attempt/encounter.
- `POST /api/jobs/{jid}/gaming/collections/{name}` — queue that collection's moments as clips
  (`{count}` optional); explicit action only, never publishes.
- `POST /api/jobs/{jid}/gaming/encounters/{eid}/render` — render one encounter whole as a wide
  16:9 video (a Full Encounter), independent of Shorts; explicit action only.
- `GET /api/gaming/profiles` — genres and games known to this build.
- `GET /api/jobs?offset=&limit=` — paginated job list.
- `GET /api/jobs/{jid}/clips?offset=&limit=` — paginated clip list.

## Package layout

```text
studio/gaming/
  schema.py          event/attempt/encounter/timeline types and validation
  profiles.py        selection
  profiles_data.py   game/genre data
  timeline.py        gaming.json, merge, corrections, cache
  encounters.py      bounded encounter grouping, support scoring, automatic selection
  scanner.py         long-video windows over existing signals
  duplicates.py      overlap and dHash
  resources.py       mode/quality budgets and semaphores
  engine.py          orchestration
  genres/            one module per genre + generic
  adapters/ocr.py    optional Tesseract
  adapters/hud.py    OCR phrase rules
studio/signalintel.py  measured picture clues (screen fade, red tint, dialogue) from the vision numbers
```

## Tests

```bash
./.venv/Scripts/python.exe tests/test_gaming_foundation.py
./.venv/Scripts/python.exe tests/test_full_encounter.py
./.venv/Scripts/python.exe tests/test_encounter_grouping.py
```

These are synthetic/plumbing tests. The full suite (`tests/run.py`) is the gate. Real-footage accuracy
(which moments are true boss attempts, which results screens are real victories) is **not** proven by
them; that requires recorded gameplay and review.

## Adding a game or genre

- Add a row to `profiles_data.GAMES` (name, aliases, genre).
- Add a genre to `profiles_data.GENRES` and, if it needs rules, a module in `genres/` implementing
  `Analyzer` (or `LabelAnalyzer` for explicit labels).
- Register it in `genres/__init__.py`.
- Add tests; do not claim real-footage accuracy until a labelled benchmark exists.

## Limitations preserved

- No invented event labels. A single kill-feed entry, health-bar change, scene cut or loud sound is not
  proof of a meaningful event.
- Evidence, confidence, method and source are stored for every event.
- The gaming pass is local and optional; the existing AI router remains the only external AI path.
- Original media, clips and publishing records are untouched.
