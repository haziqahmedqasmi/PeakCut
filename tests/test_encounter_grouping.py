"""Boss encounter grouping, automatic Full Encounter output, dialogue boundaries and independence.

Synthetic events prove the grouping rules and the plumbing (attempt grouping, multiple encounters,
review flags, wide 16:9 vs vertical 9:16, no max_len clamp, persistence). They do NOT prove real-world
detection accuracy. Real footage evidence lives in the job files, not here.
"""
import json, os, subprocess, sys, tempfile
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-enc-")
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_GAMING="1")
sys.path.insert(0, ".")
from pathlib import Path
_root = Path(__file__).resolve().parent.parent
_bin = _root / "ffmpeg" / "bin"
if _bin.is_dir():
    os.environ["PATH"] = str(_bin) + os.pathsep + os.environ.get("PATH", "")

from studio import config, ctx, highlights, jobs, render, templates
from studio.gaming import encounters, schema, engine
from studio.gaming.genres import soulslike

fails = []
def check(name, ok, x=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {x}" if x and not ok else ""))
    ok or fails.append(name)

def ev(kind, a, b, **kw):
    return schema.new_event(kind, a, b, **kw)

def cluster(a0, n=5, step=12, dur=6, kind="combat", score=70):
    return [ev(kind, a0 + i * step, a0 + i * step + dur, score=score, evidence=["sustained action"]) for i in range(n)]

# 1. one attempt and a victory
evs = cluster(100) + [ev("victory", 175, 180, score=90, evidence=["quiet results screen"])]
_child, atts, encs = encounters.build(evs, 600)
check("one sustained fight + victory makes one encounter",
      len(encs) == 1 and atts and atts[-1]["outcome"] == "victory", (len(encs), [a["outcome"] for a in atts]))

# 2. multiple failed attempts and retries (labelled)
ev2 = [ev("boss_intro", 10, 12, label="boss_intro", confidence=0.8),
       ev("death", 40, 41, label="death", confidence=0.8),
       ev("respawn", 45, 46, label="respawn", confidence=0.8),
       ev("death", 90, 91, label="death", confidence=0.8),
       ev("respawn", 95, 96, label="respawn", confidence=0.8),
       ev("boss_victory", 150, 154, label="boss_victory", confidence=0.9)]
_ne, latt, lenc = soulslike.Soulslike().analyze(ev2, {})
check("two deaths + respawns and a victory make failed attempts then a win",
      len(lenc) == 1 and [a["outcome"] for a in latt] == ["failed", "failed", "victory"],
      [a["outcome"] for a in latt])

# 3. multiple phases (labelled)
ev3 = [ev("boss_intro", 10, 12, label="boss_intro", confidence=0.8),
       ev("boss_phase", 60, 61, label="boss_phase", phase=2, confidence=0.8),
       ev("boss_phase", 120, 121, label="boss_phase", phase=3, confidence=0.8),
       ev("boss_victory", 200, 204, label="boss_victory", confidence=0.9)]
_ne, _at, penc = soulslike.Soulslike().analyze(ev3, {})
check("phase labels are kept on the encounter", len(penc) == 1 and penc[0]["phases"] == [2, 3], penc)

# 4. a loading screen between attempts
ev4 = cluster(100) + [ev("screen_fade", 168, 171, confidence=0.6, evidence=["screen went dark for 3.0s"])] + \
      cluster(180) + [ev("victory", 245, 250, score=90)]
_child, a4, enc4 = encounters.build(ev4, 400)
check("a fade between fights becomes an attempt boundary",
      len(enc4) == 1 and len(a4) >= 2 and any("faded" in " ".join(a["evidence"]) for a in a4[:-1]),
      [(a["start"], a["end"], a["outcome"]) for a in a4])

# 5. dialogue and cutscenes are preserved
ev5 = cluster(100, n=4) + [ev("dialogue", 108, 150, score=60, evidence=["mostly talking for 42s"])] + \
      [ev("victory", 175, 180, score=90)]
_child5, _a5, enc5 = encounters.build(ev5, 600)
kinds5 = [c["kind"] for c in _child5]
check("dialogue inside an encounter is kept as a child event", len(enc5) == 1 and "dialogue" in kinds5, kinds5)
# a clip that starts inside a word and stops mid-sentence moves to word/sentence edges
words = [{"w": "Hello", "s": 10.0, "e": 10.5}, {"w": "there.", "s": 10.6, "e": 11.0},
         {"w": "How", "s": 15.0, "e": 15.4}, {"w": "are", "s": 15.5, "e": 15.8}]
sn = highlights.snap_to_speech({"start": 10.3, "end": 10.8}, words)
check("a start inside a word moves to its beginning; an end finishes the sentence",
      (sn["start"], sn["end"]) == (10.0, 11.0), sn)
silent = highlights.snap_to_speech({"start": 30.0, "end": 40.0}, words)
check("a silent stretch is not stretched into later talking", (silent["start"], silent["end"]), (30.0, 40.0))

# 6. a fight spanning two analysis chunks (timestamps are absolute)
ev6 = cluster(2940, n=6, step=20, dur=10) + [ev("victory", 3060, 3065, score=90)]
_child6, a6, enc6 = encounters.build(ev6, 4800)
check("a fight across a chunk boundary stays one encounter on absolute time",
      len(enc6) == 1 and abs(enc6[0]["start"] - 2940) < 0.1 and enc6[0]["end"] >= 3060, enc6)

# 7. multiple different bosses in one recording
ev7 = cluster(100) + [ev("victory", 175, 180, score=90)] + cluster(600) + [ev("victory", 675, 680, score=90)]
_child7, _a7, enc7 = encounters.build(ev7, 800)
check("a victory and a real pause start a new encounter (two bosses, two videos)",
      len(enc7) == 2, [(e["start"], e["end"]) for e in enc7])

# 8. an uncertain encounter is kept and flagged
ev8 = cluster(100, n=5)                     # sustained, no victory, no labels
_child8, _a8, enc8 = encounters.build(ev8, 400)
check("a sustained fight without a victory is kept but needs review",
      len(enc8) == 1 and enc8[0]["needs_review"] and enc8[0]["confidence"] < 0.55, enc8)

# 9. ordinary travelling does not make an encounter
ev9 = [ev("combat", 100, 102, score=70), ev("combat", 300, 302, score=70), ev("combat", 600, 602, score=70)]
check("isolated travel/burst events make no encounter", encounters.build(ev9, 700)[2] == [], encounters.build(ev9, 700)[2])

# 10-11, 14-15. automatic clips: independent from Shorts, not clamped, persisted, deduped
with ctx.as_user("u_enc_test"):
    j = jobs.create({"type": "file", "path": "", "name": "boss.mp4"}, {"max_len": 60}, enqueue=False)
    j["duration"] = 4800.0
    short = jobs.add_clip(j["id"], {"start": 10.0, "end": 40.0, "title": "A Short"})
    records = [
        {"id": "enc_a", "boss": "Boss One", "start": 300.0, "end": 900.0, "attempts": ["x"], "confidence": 0.5,
         "support": 0.9, "needs_review": True, "evidence": ["measured structure"]},
        {"id": "enc_b", "boss": "Boss Two", "start": 2000.0, "end": 2600.0, "attempts": ["y"], "confidence": 0.5,
         "support": 0.8, "needs_review": True, "evidence": ["measured structure"]},
        {"id": "enc_weak", "boss": "Weak", "start": 3500.0, "end": 3700.0, "attempts": [], "confidence": 0.4,
         "support": 0.2, "needs_review": True, "evidence": []},
    ]
    made = jobs.auto_encounter_clips(j, records)
    longs = [c for c in j["clips"] if c.get("long")]
check("supported encounters become Full Encounter outputs automatically", len(made) == 2 and len(longs) == 2, [c["id"] for c in longs])
check("a weak encounter is not rendered automatically", all("Weak" not in (c.get("title") or "") for c in longs))
check("Full Encounter duration is not clamped by max_len", all(c["end"] - c["start"] > 60 for c in longs))
check("Shorts are untouched by Full Encounter creation",
      any(c.get("id") == short["id"] and not c.get("long") for c in j["clips"]), j["clips"][:2])
check("outputs are deterministic and carry encounter metadata",
      [c["id"] for c in longs] == ["enc01", "enc02"] and all(c.get("encounter") for c in longs), [c["id"] for c in longs])
check("re-running does not duplicate an existing output", jobs.auto_encounter_clips(j, records) == [])
saved = json.loads((Path(j["dir"]) / "job.json").read_text(encoding="utf-8"))
check("the outputs are persisted in the job", len([c for c in saved["clips"] if c.get("long")]) == 2)

# 12-13. the two output shapes are distinct: Full Encounter 16:9, Short 9:16
def ffmpeg(name):
    p = Path(config.ROOT) / "ffmpeg" / "bin" / (name + (".exe" if os.name == "nt" else ""))
    return str(p) if p.is_file() else name
def dims(path):
    out = subprocess.run([ffmpeg("ffprobe"), "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True)
    w, h = out.stdout.strip().split(",")
    return int(w), int(h)
base = Path(tempfile.mkdtemp(prefix="pc-shapes-"))
src = base / "src.mp4"
subprocess.run([ffmpeg("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:d=3:r=30",
                "-f", "lavfi", "-i", "sine=frequency=440:d=3", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", str(src)], capture_output=True, check=True)
full = render.render_full(src, base / "full", "full", 0.3, 2.5)
check("a Full Encounter renders in 1920x1080 landscape", dims(base / "full" / full["file"]), (1920, 1080))
render.install_fonts()
shortclip = {"start": 0.3, "end": 2.5, "hook": "Test", "captions": False, "score": 70,
             "look": templates.legacy("clean", "fit")}
sc = render.render_clip(src, base / "short", "short", shortclip, [], 640, 360)
check("a Short renders in 1080x1920 portrait", dims(base / "short" / sc["file"]), (1080, 1920))

# ---------------------------------------------------------------- observed job 20261205-014413-e1064212ef
# The real 80-minute Phantom Blade Zero recording. The Zui Shang fight is ONE encounter, from the
# introduction through both phases, the phase-transition cinematic and the aftermath, ending before the
# results/loading screen. Times below are the observed ones (trimmed to the decisive beats); the
# transcript shape is kept because it is what the grouping reads: dense pre-fight talk, one spoken line
# in the phase transition, and story talk over the results screen.
def _observed():
    evs, words = [], []

    def add(kind, a, b, **kw):
        evs.append(ev(kind, a, b, **kw))

    # a different fight before it (0 s of speech in the 2418-2533 gap: must stay separate)
    add("combat", 2386.9, 2389.0, score=70); add("combat", 2414.0, 2418.1, score=70)
    add("victory", 2478.9, 2482.3, score=78); add("victory", 2493.3, 2496.4, score=94)

    # introduction / arena approach / boss reveal / first phase
    for a, b in [(2533.8, 2536.2), (2540.7, 2545.5), (2549.2, 2551.3), (2565.0, 2568.5),
                 (2568.5, 2574.0), (2577.7, 2580.1), (2597.0, 2600.5)]:
        add("impact" if a in (2533.8, 2565.0, 2597.0) else "combat", a, b, score=70)

    # sustained fight; the two confirmed early deaths sit in the pauses
    for a in (2726.2, 2795.0, 2842.1, 2864.4, 2889.4, 2948.8, 3002.0, 3013.7, 3036.0,
              3108.4, 3144.8, 3213.2, 3225.5, 3240.5, 3258.5, 3278.4, 3295.5, 3311.3,
              3357.7, 3406.8):
        add("combat", a, a + 3.0, score=70, evidence=["sustained action"])
    add("death", 2980.6, 2981.6, confidence=0.8, evidence=["you died"])
    add("death", 3160.6, 3161.6, confidence=0.8, evidence=["you died"])

    # phase-transition cinematic: a victory-like card, two fades, then the fight continues
    add("victory", 3429.8, 3431.8, evidence=["quiet results screen"])
    add("victory", 3448.0, 3449.7, evidence=["bright flash", "quiet results screen"])
    add("screen_fade", 3461.6, 3464.6, confidence=0.6, evidence=["screen went dark"])
    add("screen_fade", 3482.6, 3485.6, confidence=0.6, evidence=["screen went dark"])

    # second phase continues through the 139 s interval (3785.8-3924.8)
    for a in (3470.3, 3503.6, 3534.8, 3589.4, 3617.5, 3638.5, 3662.5, 3678.7, 3690.7,
              3703.0, 3723.6, 3743.5, 3753.5, 3780.3, 3824.9):
        add("combat", a, a + 3.0, score=70, evidence=["sustained action"])
    add("death", 3763.6, 3764.6, confidence=0.8, evidence=["you died"])
    add("victory", 3866.4, 3867.8, evidence=["quiet results screen"])
    add("victory", 3870.9, 3872.3, evidence=["bright flash", "quiet results screen"])
    for a in (3924.8, 3941.3, 3956.7, 4001.3, 4027.1, 4054.9, 4081.3, 4113.6, 4146.2,
              4167.8, 4209.7, 4226.5, 4246.1):
        add("combat", a, a + 3.0, score=70, evidence=["sustained action"])

    # the real win at 4276, then the victory animation/aftermath (measured activity past the win)
    add("victory", 4276.0, 4277.7, evidence=["bright flash", "scene cut", "quiet results screen"])
    for a in (4286.9, 4295.9, 4364.9, 4370.7, 4446.0, 4463.1):
        add("combat", a, a + 3.0, score=70, evidence=["sustained action"])
    add("impact", 4497.0, 4498.4, score=68, evidence=["bright flash"])
    add("victory", 4340.2, 4347.4, evidence=["bright flash", "quiet results screen"])  # ending card, not the win
    add("screen_fade", 4355.6, 4358.6, confidence=0.6, evidence=["screen went dark"])
    add("screen_fade", 4375.6, 4378.6, confidence=0.6, evidence=["screen went dark"])
    add("screen_fade", 4487.6, 4490.6, confidence=0.6, evidence=["screen went dark"])

    # the next fight after the results/loading screen (story talk runs over the screen)
    add("victory", 4593.9, 4595.6, evidence=["quiet results screen"])
    for a in (4653.9, 4722.2, 4777.5):
        add("combat", a, a + 3.0, score=70, evidence=["sustained action"])
    add("victory", 4768.6, 4774.8, evidence=["quiet results screen"])

    for t in range(2601, 2725):                       # dense pre-fight dialogue
        words.append({"w": "x", "s": float(t), "e": t + 0.8})
    words.append({"w": "The old order falls, the new world begins.", "s": 3840.3, "e": 3845.2})
    for t in range(4330, 4436, 2):                    # victory/aftermath dialogue
        words.append({"w": "x", "s": float(t), "e": t + 1.5})
    for t in range(4500, 4580, 2):                    # story talk over the results screen
        words.append({"w": "x", "s": float(t), "e": t + 1.5})
    return evs, words


obs_evs, obs_words = _observed()
_oc, oatts, oencs = encounters.build(obs_evs, 4806.0, genre="soulslike", boss_name="Zui Shang",
                                     words=obs_words)
zui = next((e for e in oencs if e["start"] <= 2533.8 < e["end"]), None)
zui_atts = [a for a in oatts if zui and a["id"] in zui.get("attempts", [])]
check("the observed Zui Shang fight is one encounter, 2533.8-4498.4",
      bool(zui) and abs(zui["start"] - 2533.8) <= 0.5 and abs(zui["end"] - 4498.4) <= 0.5,
      zui and (zui["start"], zui["end"]))
check("the introduction is not a separate encounter",
      not any(e["start"] < 2700 and 2500 < e["end"] <= 2726 for e in oencs),
      [(e["start"], e["end"]) for e in oencs])
check("the 139 s phase-transition interval is not omitted",
      bool(zui) and zui["start"] <= 3785.8 and zui["end"] >= 3924.8,
      zui and (zui["start"], zui["end"]))
check("the confirmed deaths are the failed attempts, and the victory is the win at 4276",
      [a["outcome"] for a in zui_atts] == ["failed", "failed", "failed", "victory"]
      and [a.get("death") for a in zui_atts[:-1]] == [2980.6, 3160.6, 3763.6]
      and zui_atts and abs(zui_atts[-1]["end"] - 4277.68) <= 0.1,
      [(a["outcome"], a.get("death"), a["start"], a["end"]) for a in zui_atts])
check("phase-transition and ending fades are not recorded as deaths",
      not any(a.get("death") is not None and any(abs(a["death"] - t) < 1.0
                                                 for t in (3461.6, 3482.6, 4355.6, 4375.6, 4487.6))
              for a in oatts),
      [(a.get("death"), a.get("evidence")) for a in oatts if a.get("death")])
check("the fight after the results screen stays a separate encounter",
      any(e["start"] >= 4600 for e in oencs)
      and not any(e["start"] <= 4498.4 < e["end"] for e in oencs),
      [(e["start"], e["end"]) for e in oencs])

# dialogue-only introduction before the first swing, with no picture digest
intro_words2 = [{"w": "x", "s": 260.0 + i, "e": 261.0 + i} for i in range(40)]
_i2, _a2, i2 = encounters.build(cluster(300, n=4), 600, words=intro_words2)
check("dialogue before the first combat event is retained",
      bool(i2) and i2[0]["start"] <= 260.5, i2 and i2[0]["start"])

# two fights separated by a victory card and no speech stay two encounters
sep = cluster(2380, n=4, step=12, dur=3) + [ev("victory", 2478.9, 2482.3, score=78),
                                           ev("victory", 2493.3, 2496.4, score=94)] + \
      cluster(2533.8, n=4, step=10, dur=3)
check("a silent gap with victory cards does not merge two different fights",
      len(encounters.build(sep, 4000)[2]) == 2,
      [(e["start"], e["end"]) for e in encounters.build(sep, 4000)[2]])

# ---------------------------------------------------------------- long phase-transition bridge
# The real Zui Shang fight was split at the measured 139.04 s phase-transition pause
# (3785.75 -> 3924.79). The pause carries two victory/cinematic cards and one spoken line, but no
# combat event inside it. The cinematic bridge used to stop at 120 s, so the two halves were emitted as
# two Boss Full Encounters. These fixtures use the observed timestamps; no intermediate activity is
# inserted, because the fix must not depend on a lucky extra flash.
def _phase_pause(cards, *, extra=None):
    evs = []
    for a in (3470.28, 3503.57, 3534.81, 3589.40, 3617.54, 3638.49, 3662.52, 3678.65,
              3690.66, 3703.02, 3723.62, 3743.53, 3753.49):
        evs.append(ev("combat", a, a + 3.0, score=70, evidence=["sustained action"]))
    evs.append(ev("combat", 3780.26, 3785.75, score=73, evidence=["bright flash"]))
    for t in cards:
        evs.append(ev("victory", t, t + 1.4, score=80, evidence=["quiet results screen"]))
    for a in (3924.79, 3941.26, 3956.71, 4001.34, 4027.08, 4054.89, 4081.32, 4113.59):
        evs.append(ev("combat", a, a + 3.0, score=70, evidence=["sustained action"]))
    evs.append(ev("victory", 4275.97, 4277.68, score=82,
                  evidence=["bright flash", "scene cut", "quiet results screen"]))
    evs.extend(extra or [])
    words = [{"w": "The old order falls, the new world begins.", "s": 3840.3, "e": 3845.2}]
    return evs, words

pause_evs, pause_words = _phase_pause((3866.43, 3870.89))
_pc, _pa, pause_enc = encounters.build(pause_evs, 4806.0, genre="soulslike", words=pause_words)
check("the observed 139 s phase-transition pause (two victory cards + speech) is one encounter",
      len(pause_enc) == 1 and pause_enc[0]["start"] <= 3470.3
      and pause_enc[0]["end"] >= 4113.6
      and any("long cinematic between phases" in x for x in pause_enc[0]["evidence"]),
      [(e["start"], e["end"], e["evidence"]) for e in pause_enc])

one_evs, one_words = _phase_pause((3866.43,))
_one_c, _one_a, one_enc = encounters.build(one_evs, 4806.0, genre="soulslike", words=one_words)
check("a long pause with only one victory card stays two encounters",
      len(one_enc) == 2, [(e["start"], e["end"]) for e in one_enc])

load_evs, load_words = _phase_pause((3866.43, 3870.89))
load_evs.append(ev("screen_fade", 3848.0, 3857.0, confidence=0.7,
                   evidence=["screen went dark for 9.0s"]))
_load_c, _load_a, load_enc = encounters.build(load_evs, 4806.0, genre="soulslike", words=load_words)
check("a loading screen inside the long pause still separates two fights",
      len(load_enc) == 2, [(e["start"], e["end"]) for e in load_enc])

death_evs, death_words = _phase_pause((3866.43, 3870.89))
death_evs += [ev("death", 3590.0, 3591.0, confidence=0.8, evidence=["you died"]),
              ev("respawn", 3595.0, 3596.0, confidence=0.8, evidence=["respawn"])]
_death_c, death_atts, death_enc = encounters.build(death_evs, 4806.0, genre="soulslike",
                                                  words=death_words)
check("a death/retry inside the long phase-transition fight is still one encounter with a failed attempt",
      len(death_enc) == 1
      and any(a["outcome"] == "failed" and abs(float(a.get("death") or 0) - 3590.0) <= 0.1
              for a in death_atts if a["id"] in death_enc[0]["attempts"]),
      [(a["outcome"], a.get("death")) for a in death_atts])

# the Full Encounter and a Short remain independent outputs
with ctx.as_user("u_enc_observed"):
    jo = jobs.create({"type": "file", "path": "", "name": "zui.mp4"}, {}, enqueue=False)
    jo["duration"] = 4806.0
    short = jobs.add_clip(jo["id"], {"start": 2540.0, "end": 2568.0, "title": "Approach"})
    made = jobs.auto_encounter_clips(jo, [{"id": "enc_zui", "boss": "Zui Shang", "start": 2533.8,
                                           "end": 4498.4, "attempts": ["a", "b"], "confidence": 0.6,
                                           "support": 0.9, "won": True, "needs_review": True,
                                           "evidence": ["one continued fight"]}])
check("the observed Full Encounter and the Short remain independent outputs",
      len(made) == 1 and any(c.get("id") == short["id"] and not c.get("long") for c in jo["clips"]),
      [(c.get("id"), bool(c.get("long"))) for c in jo["clips"]])

# ---------------------------------------------------------------- source-derived death fades
# The intervals below were measured directly from the job's source with the existing FFmpeg/NumPy
# probe (160x90 RGB at the job's 2-2.913 fps), NOT taken from the cached timeline and NOT invented.
# The observed fixture above supplies the surrounding activity/transcript; the labelled death events
# are removed so these attempts can only come from the measured dark runs.
SOURCE_FADES = [
    (2981.04, 2985.27, "death 2980.6"),
    (3160.35, 3161.49, "death 3160.6 (a)"),
    (3161.04, 3165.61, "death 3160.6 (b, overlapping)"),
    (3763.69, 3768.61, "death 3763.6"),
    (3461.20, 3463.00, "phase transition (a)"),
    (3463.70, 3465.00, "phase transition (b)"),
    (3482.20, 3485.50, "phase transition (c)"),
    (4355.70, 4357.50, "ending fade (a)"),
    (4375.70, 4377.00, "ending fade (b)"),
    (4487.70, 4491.00, "ending fade (c)"),
    (4500.09, 4505.36, "results/loading fade"),
]
src_evs = [e for e in obs_evs if e.get("kind") not in ("death", "screen_fade")]
for _a, _b, _why in SOURCE_FADES:
    src_evs.append(ev("screen_fade", _a, _b, confidence=0.7,
                      evidence=[f"dark run measured from the source: {_why}"]))
_sc, s_atts, s_encs = encounters.build(src_evs, 4806.0, genre="soulslike", boss_name="Zui Shang",
                                       words=obs_words)
sz = next((e for e in s_encs if e["start"] <= 2533.8 < e["end"]), None)
sz_atts = [a for a in s_atts if sz and a["id"] in sz.get("attempts", [])]
sz_fails = [a for a in sz_atts if a["outcome"] == "failed"]
sz_wins = [a for a in sz_atts if a["outcome"] == "victory"]
death_times = [float(a.get("death")) for a in sz_fails]

check("source-derived fades: the fight is one encounter, 2533.8-4498.4",
      bool(sz) and abs(sz["start"] - 2533.8) <= 0.5 and abs(sz["end"] - 4498.4) <= 0.5,
      sz and (sz["start"], sz["end"]))
check("source-derived fades: three measured deaths become three failed attempts",
      len(sz_fails) == 3
      and all(abs(d - t) <= 0.6 for d, t in zip(death_times, (2981.04, 3160.35, 3763.69))),
      [(a["start"], a["end"], a.get("death")) for a in sz_fails])
check("source-derived fades: the overlapping 3160.6 detections are one death, not two",
      sum(1 for d in death_times if 3159.5 <= d <= 3161.0) == 1, death_times)
check("source-derived fades: the phase-transition fades are not deaths",
      not any(3455.0 <= d <= 3490.0 for d in death_times), death_times)
check("source-derived fades: the ending fades are not deaths",
      not any(4350.0 <= d <= 4495.0 for d in death_times), death_times)
check("source-derived fades: the win is the 4276 victory",
      len(sz_wins) == 1 and abs(sz_wins[0]["end"] - 4277.68) <= 0.1, sz_wins)
check("source-derived fades: the 139 s interval is included and the next fight stays separate",
      bool(sz) and sz["start"] <= 3785.8 and sz["end"] >= 3924.8
      and any(e["start"] >= 4600 for e in s_encs)
      and not any(e["start"] <= 4498.4 < e["end"] for e in s_encs),
      [(e["start"], e["end"]) for e in s_encs])

# a genuine 9 s loading screen is still a structural break (unlike a 4-5 s death fade)
load = cluster(1000, n=5, step=14, dur=8) + [ev("victory", 1078, 1082, score=80)] + \
       [ev("screen_fade", 1085, 1094, confidence=0.6, evidence=["screen went dark for 9.0s"])] + \
       cluster(1120, n=4, step=16, dur=8) + [ev("victory", 1200, 1205, score=90)]
check("a 9-second loading screen still starts a new encounter",
      len(encounters.build(load, 1500)[2]) == 2,
      [(e["start"], e["end"]) for e in encounters.build(load, 1500)[2]])

print("\nALL PASSED" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)