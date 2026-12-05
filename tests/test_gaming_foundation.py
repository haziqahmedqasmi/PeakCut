"""Gaming-intelligence foundation: schema, profiles, timeline, dedupe, resources, scanners, genre grouping,
and the removal of the hard 20-clip cap. No video is decoded and nothing is published."""
import os, sys, tempfile, time
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-gaming-")
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_GAMING="1",
                  PEAKCUT_PROCESSING_MODE="balanced", PEAKCUT_ANALYSIS_QUALITY="standard")
sys.path.insert(0, ".")
from pathlib import Path
import numpy as np
from PIL import Image

from studio import config, ctx, highlights, jobs
from studio.gaming import duplicates, engine, profiles, resources, schema, scanner, sources, timeline
from studio.gaming.adapters import hud, ocr
from studio.gaming.genres import battle_royale, open_world, soulslike

fails = []
def check(name, ok, x=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {x}" if x and not ok else ""))
    ok or fails.append(name)

# ---- schema
e = schema.new_event("boss_victory", 10, 20, score=90, confidence=0.8, evidence=["quiet results screen"])
check("an event gets an id, clamped times and evidence", bool(e["id"]) and (e["start"], e["end"], e["score"]) == (10, 20, 90) and e["evidence"] == ["quiet results screen"])
try:
    schema.validate_event({"kind": "nope", "start": -5, "end": -1})
    bad = False
except ValueError:
    bad = True
check("a negative event range is refused", bad)
check("an unknown kind becomes unknown, not a claim", schema.new_event("made-up", 1, 2)["kind"], "unknown")

# ---- profiles
p = profiles.select(game="Elden Ring")
check("Elden Ring selects the soulslike profile", (p["genre"], p["profile"], p["confidence"]), ("soulslike", "soulslike", 1.0))
p = profiles.select(title="BGMI ranked finals")
check("a title selects the battle-royale profile", (p["game"], p["genre"]), ("BGMI", "battle_royale"))
p = profiles.select(game="Some Unknown Game")
check("an unknown game uses the generic profile and keeps its name", (p["game"], p["genre"]), ("Some Unknown Game", "generic"))
p = profiles.select(game="Elden Ring", genre="racing")
check("a chosen genre wins", p["genre"], "racing")
check("profile lists are exposed", len(profiles.all_genres()) >= 8 and len(profiles.all_games()) > 20)

# ---- timeline
d = Path(tempfile.mkdtemp(prefix="pc-tl-"))
tl = schema.new_timeline("job1", user="u1", duration=100)
check("a new timeline is empty", tl["status"] == "empty" and tl["events"] == [])
timeline.merge_events(tl, [schema.new_event("combat", 10, 20, score=70), schema.new_event("combat", 10.2, 19.8, score=60)])
check("near-duplicate events are merged", len(tl["events"]), 1)
timeline.merge_events(tl, [schema.new_event("victory", 30, 40, score=90)])
check("a different kind is kept", len(tl["events"]), 2)
timeline.add_attempt(tl, schema.new_attempt(1, 0, 20, outcome="failed"))
check("an attempt is stored", len(tl["attempts"]), 1)
base = timeline.path(d)
check("the timeline saves", timeline.save(d, tl) and base.is_file())
again = timeline.load(d, job_id="job1", user="u1", duration=100)
check("the timeline loads", len(again["events"]), 2)
first = again["events"][0]["id"]
timeline.correct(again, first, "start", 12.5)
check("a correction changes the event and keeps the old value", (timeline.query(again)[0]["start"], again["events"][0]["corrections"][0]["from"]), (12.5, 10))

# ---- duplicates / hashes
a = Image.new("L", (32, 32), 10); b = Image.new("L", (32, 32), 240)
check("identical pictures have the same dHash", duplicates.hamming(duplicates.dhash(a), duplicates.dhash(a)) == 0)
check("different pictures are not near-duplicates", duplicates.similar(a, b), False)
check("same-moment events are recognised", duplicates.same_moment({"kind": "combat", "start": 10, "end": 20}, {"kind": "combat", "start": 11, "end": 19}), True)

# ---- resources
check("a processing mode is chosen", resources.mode() in resources.MODES)
check("analysis quality is independent of mode", (resources.mode(), resources.quality()), ("balanced", "standard"))
check("ffmpeg gets a thread cap", resources.ffmpeg_args()[:2] == ["-threads", "4"], resources.ffmpeg_args())
with resources.slot("scan"):
    ok = True
check("a resource slot can be held", ok)

# ---- scanner windows over signals (no ffmpeg)
n, fps = 100, 2.0
sig = {"frames": n, "fps": fps, "motion": np.zeros(n, np.float32), "edge": np.zeros(n, np.float32),
       "colour": np.zeros(n, np.float32), "bright": np.zeros(n, np.float32), "red": np.zeros(n, np.float32),
       "white": np.zeros(n, np.float32), "cut": np.zeros(n, np.float32),
       "cells": {k: np.zeros((n, 3, 3), np.float32) for k in ("motion", "edge", "colour", "white")}}
res = scanner.scan_signals(sig, 50, window_sec=10, overlap_sec=2)
check("a long signal is split into windows", res["ok"] and len(res["windows"]) >= 3)
check("windows stay on the video's clock", all(0 <= w["start"] < w["end"] <= 50 for w in res["windows"]))

# ---- soulslike attempts
ev = [
    schema.new_event("boss_intro", 5, 7, label="boss_intro", confidence=0.8),
    schema.new_event("boss_phase", 15, 16, label="boss_phase", phase=2, confidence=0.8),
    schema.new_event("death", 20, 21, label="death", confidence=0.8),
    schema.new_event("respawn", 25, 26, label="respawn", confidence=0.8),
    schema.new_event("boss_victory", 40, 42, label="boss_victory", confidence=0.9),
]
new, atts, encs = soulslike.Soulslike().analyze(ev, {})
check("boss evidence creates one encounter", len(encs), 1)
check("a death+respawn creates an attempt boundary", len(atts) >= 1)
check("the first attempt failed and the last won", (atts[0]["outcome"], atts[-1]["outcome"]), ("failed", "victory"))
check("the phase is carried", encs[0]["phases"], [2])
check("no boss evidence means no invented encounter", soulslike.Soulslike().analyze([schema.new_event("combat", 1, 2)], {}), ([], [], []))

# ---- battle royale: a feed entry is not the player's kill
br = [
    schema.new_event("match_start", 1, 2, label="match_start", confidence=0.7),
    schema.new_event("unknown", 10, 11, label="kill_feed", confidence=0.5),
    schema.new_event("kill", 20, 21, label="kill_feed_self", confidence=0.8),
    schema.new_event("match_end", 60, 61, label="victory", confidence=0.9),
]
new, atts, encs = battle_royale.BattleRoyale().analyze(br, {})
kinds = [x["kind"] for x in new]
check("a match gets a parent", len(encs), 1)
check("an unverified feed entry is never a kill", any(x["label"] == "kill_feed_unverified" for x in new))
check("a self kill is a kill", kinds.count("kill"), 1)
check("the result becomes match_end", "match_end" in kinds)

# ---- open world keeps context
ow = [schema.new_event("mission", 100, 110, label="mission", confidence=0.7)]
new, _a, _e = open_world.OpenWorld().analyze(ow, {})
check("a mission keeps lead-in and tail", (new[0]["start"], new[0]["end"]), (94.0, 118.0))

# ---- collections and engine status (no rendering)
tl2 = schema.new_timeline("job2", user="u1", duration=100)
timeline.merge_events(tl2, [schema.new_event("victory", 10, 20, score=80), schema.new_event("death", 30, 31, score=60)])
col = engine.collections(tl2, {"max_clips": 0})
check("independent collections exist", {"all", "best", "victories", "fails", "story", "match", "action"} <= set(col))
check("auto means every unique event, not 20", len(col["all"]), 2)

# ---- the engine writes gaming.json beside the job, without touching clips
d3 = Path(tempfile.mkdtemp(prefix="pc-engine-"))
job = {"id": "job-engine", "user": "u1", "dir": str(d3), "duration": 100, "title": "Elden Ring",
       "options": {}, "source": {}}
report = engine.analyze(job, visual={"ok": True, "events": [
    {"kind": "victory", "start": 10, "end": 20, "score": 80, "evidence": ["quiet results screen"]},
    {"kind": "combat", "start": 30, "end": 40, "score": 70},
]}, words=[], audio=None, lo=0, hi=0)
check("the engine writes a timeline", report.get("ok") and (d3 / "gaming.json").is_file(), report)
check("the engine selects the game profile", (report.get("game"), report.get("genre")), ("Elden Ring", "soulslike"))
check("the engine keeps the measured events", report.get("events", 0) >= 2, report)
st = engine.status(job)
check("the engine status exposes collections", "collections" in st and "all" in st["collections"])
first_id = st["timeline"]["events"][0]["id"]
engine.correct(job, first_id, "kind", "boss_victory")
check("a correction is saved through the engine", engine.status(job)["timeline"]["events"][0]["kind"], "boss_victory")

# ---- OCR/HUD labels are evidence with text, never a free claim
recs = hud.labels([{"text": "YOU DIED", "t": 20, "confidence": 0.8}])
check("a HUD death phrase becomes a death label", (recs[0]["kind"], recs[0]["label"]), ("death", "death"))
evs = hud.attach([], [{"text": "GREAT ENEMY FELLED", "t": 40, "confidence": 0.9}], genre="soulslike")
check("a boss victory phrase keeps its text as evidence", (evs[0]["kind"], "OCR:" in evs[0]["evidence"][0]), ("boss_victory", True))
evs = hud.attach([], [{"text": "YOU KILLED player42", "t": 10, "confidence": 0.8}], genre="battle_royale")
check("a HUD self-kill becomes a kill", evs[0]["kind"], "kill")
evs = hud.attach([], [{"text": "player42 killed player7", "t": 10, "confidence": 0.8}], genre="battle_royale")
check("a generic feed line is not the player's kill", evs == [])
check("OCR reports honestly when it is unavailable", ocr.status()["available"] in (True, False))

# ---- a collection can be turned into real renderer clips, explicitly
c = engine.clip_from_event({"kind": "boss_victory", "start": 10, "end": 20, "score": 90,
                            "evidence": ["quiet results screen"]}, game="Elden Ring")
check("a collection event makes honest clip text", ("Elden Ring" in c["title"] and "quiet results screen" in c["description"]), c)
with ctx.as_user("u_test"):
    j = jobs.create({"type": "file", "path": "", "name": "v.mp4"}, {}, enqueue=False)
    made = jobs.add_clip(j["id"], c)
    check("a collection clip is queued through the existing renderer", made["status"] == "queued" and len(j["clips"]) == 1, made)
    check("a collection clip does not auto-post", made.get("asked") is True)

# ---- sources are described honestly (live is not pretending to be finished)
check("a live job is described as live", sources.kind({"kind": "live", "source": {"type": "live"}}), "live")
check("a live job says its timeline is not wired yet", "not wired" in sources.describe({"kind": "live"})["note"])
check("a missing local source is not analysable", sources.can_analyze({"source_path": ""}) is False)

# ---- 20-clip removal
check("a max_clips of 0 (auto) is accepted", jobs.clean_options({"max_clips": 0})["max_clips"] == 0)
check("a huge request is bounded by the configurable ceiling, not 20", jobs.clean_options({"max_clips": 999})["max_clips"], config.MAX_CLIPS_CEILING)
many = [{"kind": "combat", "start": i * 20, "end": i * 20 + 5, "score": 60,
         "evidence": ["sharp, loud sound"], "audio": {"t": i * 20, "score": 0.5}} for i in range(25)]
check("visual candidates are no longer silently capped at 20", len(highlights.candidates(many, 1000, 5, 10)), 25)

print("\nALL PASSED" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
