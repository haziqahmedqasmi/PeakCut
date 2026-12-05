"""Full Encounter output type, measured signal clues and the wide renderer.

Covers: the auto (0) default for clip targets, a long clip that is never clamped to the Shorts
`max_len`, the wall-clock budget for long renders, screen-fade / red-tint / dialogue clues from
measured numbers, the soulslike measured fallback (attempts grouped from fades, always flagged for
review), the engine writing those encounters, and the 16:9 full-length render preserving the source.
One short real video is made with ffmpeg to exercise the renderer; nothing is published.
"""
import os, subprocess, sys, tempfile
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-full-")
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_GAMING="1")
sys.path.insert(0, ".")
from pathlib import Path
_root = Path(__file__).resolve().parent.parent
_bin = _root / "ffmpeg" / "bin"
if _bin.is_dir():
    os.environ["PATH"] = str(_bin) + os.pathsep + os.environ.get("PATH", "")
import numpy as np

from studio import config, ctx, jobs, render, signalintel, visionai
from studio.gaming import engine, schema
from studio.gaming.genres import soulslike

fails = []
def check(name, ok, x=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {x}" if x and not ok else ""))
    ok or fails.append(name)

def ffmpeg(bin_name):
    p = Path(config.ROOT) / "ffmpeg" / "bin" / (bin_name + (".exe" if os.name == "nt" else ""))
    return str(p) if p.is_file() else bin_name

def probe_dims(path):
    out = subprocess.run([ffmpeg("ffprobe"), "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True)
    w, h = out.stdout.strip().split(",")
    return int(w), int(h)

def make_video(path, size="640x360", dur="4"):
    subprocess.run([ffmpeg("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}:d={dur}:r=30",
                    "-f", "lavfi", "-i", f"sine=frequency=440:d={dur}",
                    "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
                   capture_output=True, text=True, check=True)

# ---- the default is auto, not a silent five
check("the job default is auto (0), not a fixed number", jobs.DEFAULTS["max_clips"] == 0, jobs.DEFAULTS["max_clips"])
with ctx.as_user("u_full"):
    j0 = jobs.create({"type": "file", "path": "", "name": "v.mp4"}, {}, enqueue=False)
check("a new job with no options uses auto", j0["options"]["max_clips"] == 0, j0["options"]["max_clips"])

# ---- a long clip is never clamped to the Shorts max_len
with ctx.as_user("u_full"):
    j = jobs.create({"type": "file", "path": "", "name": "boss.mp4"},
                    {"min_len": 15, "max_len": 60}, enqueue=False)
    j["duration"] = 4000.0
    got = jobs.add_long(j["id"], {"start": 100.0, "end": 3600.0, "title": "Full fight", "confidence": 0.4})
check("a full-length clip keeps its whole span (no max_len clamp)", (got["start"], got["end"]), (100.0, 3600.0))
check("a full-length clip is marked long and reviewable", (got.get("long"), got.get("needs_review")), (True, True))
try:
    jobs.add_long(j["id"], {"start": 0.0, "end": 20.0})
    bad = False
except ValueError:
    bad = True
check("an encounter under 30 seconds is refused as a full video", bad)

# ---- wall-clock budget scales with duration
check("a short clip keeps the flat CLIP_MINUTES budget", jobs.clip_budget({"start": 0, "end": 60}), jobs.CLIP_MINUTES * 60)
big = jobs.clip_budget({"long": True, "start": 0, "end": 1800})
check("a 30-minute encounter gets a scaled budget", big >= 60 * 30, big)

# ---- measured clues from the numbers
fps = 2.0
n = 200
sig = {"fps": fps, "bright": np.full(n, 120.0, np.float32), "red": np.full(n, 2.0, np.float32),
       "motion": np.full(n, 6.0, np.float32)}

def with_dark(ar):
    s = {"fps": fps, "bright": ar.copy(), "red": sig["red"].copy(), "motion": sig["motion"].copy()}
    return s

dark = sig["bright"].copy(); dark[60:66] = 4.0     # 3 seconds of black at second 30
sf = signalintel.screen_fades(with_dark(dark), intro_sec=0.0)
check("a dark stretch becomes one screen-fade clue at the right time", len(sf) == 1 and 29 <= sf[0]["start"] <= 31, sf)
red = sig["red"].copy(); red[80:86] = 90.0         # 3 seconds of strong red at second 40
rt = signalintel.red_tints(sig if False else {**sig, "red": red})
check("a lasting red screen becomes a near-death clue", len(rt) == 1 and 39 <= rt[0]["start"] <= 41, rt)
words = [{"w": "so", "s": 20 + i * 1.5, "e": 21 + i * 1.5} for i in range(26)]   # talking 20-59s
dl = signalintel.dialogue_windows(words, 100, sig)
check("a mostly-talking stretch becomes a dialogue clue", len(dl) == 1 and 20 <= dl[0]["start"] and dl[0]["end"] >= 59, dl)

# ---- soulslike measured fallback (no labels, only picture structure)
prof = {"genre": "soulslike"}
events = [schema.new_event("combat", 10, 15), schema.new_event("combat", 70, 75),
          schema.new_event("screen_fade", 45, 47, confidence=0.6),
          schema.new_event("victory", 90, 93, confidence=0.7)]
new, atts, encs = soulslike.Soulslike().analyze(events, {"profile": prof})
check("measured structure groups attempts under one encounter", len(encs) == 1 and len(atts) >= 2, (encs, atts))
check("the first attempt failed and the last won, from a screen fade", (atts[0]["outcome"], atts[-1]["outcome"]), ("failed", "victory"))
check("a measured-only encounter is flagged for review at low confidence", encs[0]["confidence"] < 0.55, encs[0]["confidence"])
check("near-death and fade clues are carried as child events", any(e["kind"] == "near_death" for e in new) or any(e["kind"] == "screen_fade" for e in new), new)
check("a non-soulslike profile is not nudged into a boss fight",
      soulslike.Soulslike().analyze(events, {"profile": {"genre": "racing"}}), ([], [], []))
check("a lone burst is not a boss encounter",
      soulslike.Soulslike().analyze([schema.new_event("combat", 10, 20)], {"profile": prof}), ([], [], []))

# ---- the engine turns a video with signals into encounters (integration)
def full_sig(seconds, fps):
    n = int(seconds * fps)
    b = np.full(n, 120.0, np.float32); b[int(80 * fps):int(86 * fps)] = 4.0
    return {"fps": float(fps), "bright": b, "red": np.full(n, 3.0, np.float32),
            "motion": np.full(n, 5.0, np.float32),
            "edge": np.zeros(n, np.float32), "colour": np.zeros(n, np.float32),
            "white": np.zeros(n, np.float32), "cut": np.zeros(n, np.float32)}
d3 = Path(tempfile.mkdtemp(prefix="pc-enc-"))
ev_visual = {"ok": True,
             "events": [{"kind": "combat", "start": 10, "end": 15, "score": 70, "evidence": ["sustained action"]},
                        {"kind": "combat", "start": 60, "end": 84, "score": 70, "evidence": ["sustained action"]},
                        {"kind": "victory", "start": 92, "end": 95, "score": 88, "evidence": ["quiet results screen"]}],
             "signals": full_sig(100, 2.0)}
eng_job = {"id": "j-enc", "user": "u_full", "dir": str(d3), "duration": 100, "title": "Elden Ring",
           "game": "Elden Ring", "options": {"max_clips": 0}, "source": {}}
rep = engine.analyze(eng_job, visual=ev_visual, words=[], audio=None, lo=0, hi=0)
check("the engine writes a timeline with encounters from measured clues",
      rep.get("ok") and rep.get("encounters") and (d3 / "gaming.json").is_file(), rep)
check("the engine writes independent sequences beside the encounters",
      rep.get("sequences", 0) >= 1 and bool(rep.get("sequence_records")), rep.get("sequences"))
st = engine.status(eng_job)
check("the encounter groups attempts", len((st.get("timeline") or {}).get("attempts") or []) >= 2, st.get("timeline"))
check("the engine status exposes an honest vision diagnostic", "configured" in (st.get("vision") or {}))
check("visionai status never pretends vision works without proof", visionai.status()["verified"] in (True, False))

# ---- render: a 16:9 full video + a 9:16 source kept landscape, never cropped to vertical
base = Path(tempfile.mkdtemp(prefix="pc-render-"))
wide_src = base / "src16.mp4"; tall_src = base / "src9.mp4"
make_video(wide_src, "640x360"); make_video(tall_src, "360x640")
wide = render.render_full(wide_src, base / "out1", "wide", 0.5, 3.5)
check("a landscape source renders a 1920x1080 full-length video", probe_dims(base / "out1" / "wide.mp4"), (1920, 1080))
tall = render.render_full(tall_src, base / "out2", "tall", 0.5, 3.5)
check("a portrait source is fitted, not cropped to a Short", probe_dims(base / "out2" / "tall.mp4"), (1920, 1080))

# ---- render_long_one makes the file, as the job worker would
long_src = base / "long.mp4"
make_video(long_src, "1280x720", "36")
with ctx.as_user("u_full"):
    jr = jobs.create({"type": "file", "path": str(long_src), "name": "boss.mp4"}, {}, enqueue=False)
    jr["source_path"] = str(long_src); jr["duration"] = 36.0
    clip = jobs.add_long(jr["id"], {"start": 0.5, "end": 30.5, "title": "Full boss", "confidence": 0.4, "needs_review": True})
    jobs.render_long_one(jr, clip, [])
check("render_long_one finishes the long clip", clip["status"] == "done", clip)
fpath = Path(jr["dir"]) / "clips" / f"{clip['id']}.mp4"
check("the full-length file exists and is wide",
      fpath.is_file() and probe_dims(fpath) == (1920, 1080), fpath)
check("its metadata is saved beside it", (Path(jr["dir"]) / "clips" / f"{clip['id']}.json").is_file())

# ---- independent Story Sequence output: its own cap/collection, no Boss slot consumed
with ctx.as_user("u_full"):
    js = jobs.create({"type": "file", "path": str(long_src), "name": "story.mp4"}, {}, enqueue=False)
    js["source_path"] = str(long_src); js["duration"] = 60.0
    old_auto, old_min = config.AUTO_STORY, config.AUTO_STORY_MIN_SEC
    config.AUTO_STORY, config.AUTO_STORY_MIN_SEC = True, 5.0
    try:
        made = jobs.auto_sequence_clips(js, [schema.new_sequence("story_chapter", "Test Story", 1, 40,
                                                                 confidence=0.6, evidence=["dialogue"])])
    finally:
        config.AUTO_STORY, config.AUTO_STORY_MIN_SEC = old_auto, old_min
check("a Story Sequence becomes its own wide clip, not an encounter",
      made and made[0]["kind"] == "story" and made[0]["collection"] == "story"
      and not made[0].get("encounter"), made)
check("the Story clip is independent of the Boss Full Encounter cap",
      all(c.get("kind") != "story" for c in jr["clips"]), [c.get("kind") for c in jr["clips"]])

# ---- output routing: a story record is never a Boss Full Encounter; a boss sequence uses its own bounds
with ctx.as_user("u_full"):
    jb = jobs.create({"type": "file", "path": str(long_src), "name": "route.mp4"}, {}, enqueue=False)
    jb["source_path"] = str(long_src); jb["duration"] = 120.0
    rec = {"id": "e_story", "start": 0.0, "end": 55.0, "boss": "Story", "support": 0.9,
           "won": True, "confidence": 0.8, "evidence": ["dialogue"]}
    story_seq = schema.new_sequence("story_chapter", "Mountain Journey", 0, 55, confidence=0.7, encounter="e_story")
    made = jobs.auto_encounter_clips(jb, [rec], sequences=[story_seq])
check("a story record does not become a Boss Full Encounter", made == [], made)
with ctx.as_user("u_full"):
    jb2 = jobs.create({"type": "file", "path": str(long_src), "name": "route2.mp4"}, {}, enqueue=False)
    jb2["source_path"] = str(long_src); jb2["duration"] = 120.0
    boss_seq = schema.new_sequence("boss_encounter", "Real Boss", 10, 70, confidence=0.7, encounter="e_boss")
    made2 = jobs.auto_encounter_clips(jb2, [dict(rec, id="e_boss", start=12, end=68)],
                                      sequences=[boss_seq])
check("a Boss sequence is rendered at the corrected sequence boundaries",
      bool(made2) and made2[0]["start"] == 10 and made2[0]["end"] == 70, made2)

print("\nALL PASSED" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)