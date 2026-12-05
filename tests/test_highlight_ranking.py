"""Shorts ranking regressions, built from the real 80-minute Phantom Blade Zero evidence.

The cancelled job's clips were dominated by measured "victories" with no sound
(`bright flash; scene cut; quiet results screen`) — menus and map transitions — and by flash-only
impacts. These tests pin the evidence rules that keep travel/menus out of Shorts while keeping real
combat, victories, deaths, near-deaths, exploration and dialogue. Synthetic events only; real-footage
accuracy still needs a recorded run.
"""
import os, sys, tempfile
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-rank-")
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_GAMING="1")
sys.path.insert(0, ".")
from studio import highlights
from studio.gaming import encounters

fails = []
def check(name, ok, x=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {x}" if x and not ok else ""))
    ok or fails.append(name)

def cand(events, **kw):
    return highlights.candidates(events, 3000, 15, 60, game="phantombladezero", **kw)

def ev(kind, a, b, **kw):
    d = {"kind": kind, "start": a, "end": b, "score": kw.pop("score", 65),
         "evidence": kw.pop("evidence", [])}
    d.update(kw)
    return d

# Real cancelled-job patterns
MENU_VIC = ev("victory", 106, 121, score=80, victory=True,
              evidence=["bright flash", "scene cut", "quiet results screen"])
TRANSITION = ev("impact", 541, 542, score=80, impact=True, evidence=["bright flash", "scene cut"])
LOADING = ev("combat", 700, 701, score=70, evidence=["scene cut"])
TRAVEL = ev("combat", 900, 903, score=75, evidence=["sustained action"])

def fight(start, n=5, step=7, dur=2, score=80):
    return [ev("impact", start + i * step, start + i * step + dur, score=score, impact=True,
               audio={"t": start + i * step, "score": 0.6}, evidence=["bright flash", "deep boom"])
            for i in range(n)]

BOSS = fight(100)
REAL_VICTORY = ev("victory", 145, 150, score=80, victory=True,
                  audio={"t": 146, "score": 0.7}, evidence=["bright flash", "quiet results screen", "deep boom"])

# 1. travel does not outrank boss combat (and is not selected)
cs = cand(BOSS + [REAL_VICTORY, TRAVEL])
boss_scores = [c["score"] for c in cs if c["visual_kind"] in ("impact", "victory")]
travel_scores = [c["score"] for c in cs if c["start"] >= 895]
check("boss combat and a real victory are selected while ordinary travel is not",
      boss_scores and not travel_scores, (boss_scores[:3], travel_scores))

# 2. a map transition is not a highlight on its own
check("a scene-cut map transition makes no Short", cand([TRANSITION]) == [])

# 3. a loading screen is rejected as a standalone highlight
check("a scene-cut loading screen makes no Short", cand([LOADING]) == [])

# 4. interesting exploration is still eligible
DISC = ev("discovery", 1200, 1210, score=60, evidence=["new area"])
check("an exploration/discovery moment is still eligible", len(cand([DISC])) == 1, cand([DISC]))

# 5. boss fights rank highly
top = cand(BOSS + [REAL_VICTORY])
check("a sustained fight with sound produces high-scoring clips",
      top and top[0]["score"] >= 85, [c["score"] for c in top[:4]])

# 6. failed attempts stay eligible
DEATH = ev("death", 1300, 1302, score=60, evidence=["screen faded to black"])
check("a failed attempt (death) stays eligible", len(cand([DEATH])) == 1)

# 7. near-death moments stay eligible
NEAR = ev("near_death", 1400, 1406, score=55, evidence=["screen stayed red"])
check("a near-death moment stays eligible", len(cand([NEAR])) == 1)

# 8. a real victory ranks highly; menu results screens do not
real = [c for c in cand([REAL_VICTORY]) if c["visual_kind"] == "victory"]
check("a sound-backed victory is a high-ranked Short", real and real[0]["score"] >= 85, real)
check("the cancelled job's no-sound menu results screens are not Shorts", cand([MENU_VIC]) == [])

# 9. dialogue edges respect sentences
words = [{"w": "Hello", "s": 20.0, "e": 20.4}, {"w": "there", "s": 20.5, "e": 20.9},
         {"w": "friend.", "s": 21.0, "e": 21.4}, {"w": "Again", "s": 23.0, "e": 23.4}]
sn = highlights.snap_to_speech({"start": 21.2, "end": 21.3}, words)
check("a dialogue Short starts at the sentence, not mid-line", sn["start"] == 20.0, sn)

# 10. dialogue/cutscene footage is not discarded for low motion
DIALOGUE = ev("dialogue", 1500, 1530, score=50, evidence=["mostly talking for 30s"])
check("a quiet dialogue stretch stays eligible", len(cand([DIALOGUE])) == 1)

# 11. duplicate highlights are prevented
chosen = highlights.choose([{"start": 10, "end": 20, "score": 80}, {"start": 11, "end": 19, "score": 70}])
check("overlapping highlights are deduplicated", len(chosen) == 1)

# 12-13. Shorts filtering never removes footage from the Full Encounter timeline
enc_events = [{"kind": "combat", "start": 100, "end": 120, "score": 70},
              {"kind": "combat", "start": 125, "end": 130, "score": 45},   # low-ranked context (travel)
              {"kind": "combat", "start": 133, "end": 140, "score": 70},
              {"kind": "victory", "start": 145, "end": 150, "score": 70}]
_child, _atts, encs = encounters.build(enc_events, 200)
check("the Full Encounter covers low-ranked travel footage inside it",
      len(encs) == 1 and encs[0]["start"] <= 100 and encs[0]["end"] >= 145, encs)
check("Shorts filtering does not mutate the encounter timeline", len(enc_events) == 4)

# 14. event-aware durations: sustained fights are longer, single hits stay short
long_clips = cand(fight(200, n=6, step=7, dur=2))
check("a sustained fight gets a longer Short, not a fixed 15 s",
      long_clips and (long_clips[0]["end"] - long_clips[0]["start"]) >= 30,
      [(c["start"], c["end"]) for c in long_clips[:2]])
single = cand([ev("impact", 400, 402, score=80, impact=True, audio={"t": 401, "score": 0.6},
                  evidence=["bright flash", "deep boom"])])
check("a lone hit is a short event-centred Short, not padded to 15 s of filler",
      single and 5 <= single[0]["end"] - single[0]["start"] <= 22
      and single[0]["start"] <= 400 and single[0]["end"] >= 402,
      [(c["start"], c["end"]) for c in single])

# 15. the real cancelled-job pattern does not dominate the list
mixed = [MENU_VIC, TRANSITION, LOADING, TRAVEL] + BOSS + [REAL_VICTORY, DISC, DEATH, NEAR, DIALOGUE]
cs = cand(mixed)
kinds = [c["visual_kind"] for c in cs]
check("menus/transitions are gone from a mixed list",
      not any(c["visual_kind"] == "victory" and not c.get("audio_hit") for c in cs), kinds)
check("meaningful events remain in the mixed list", {"impact", "discovery", "death", "near_death", "dialogue"} & set(kinds), kinds)

# ---- real 10-minute job patterns (sound evidence present elsewhere, so strict rules apply) ----
SND = ev("impact", 2000, 2003, score=80, impact=True, audio={"t": 2001, "score": 0.6},
         evidence=["bright flash", "deep boom"])
HUD_VIC = ev("victory", 234, 240, score=91, victory=True,
             evidence=["on-screen text changed", "quiet results screen"], hud=True)
HUD_IMPACT = ev("impact", 114, 116, score=81, impact=True, hud=True,
                evidence=["bright flash", "on-screen text changed"])
SCENE_VIC = ev("victory", 514, 518, score=77, victory=True, evidence=["scene cut", "quiet results screen"])
EMPTY = ev("combat", 700, 706, score=60, evidence=[])
cs = cand([SND, HUD_VIC, HUD_IMPACT, SCENE_VIC, EMPTY])
check("the 10-minute job's HUD/menu results screens are not Shorts",
      not any(c["visual_kind"] == "victory" for c in cs), [c["visual_kind"] for c in cs])
check("HUD-only impacts and empty wandering are not Shorts",
      not any(110 <= c["start"] <= 120 or 700 <= c["start"] <= 710 for c in cs), [(c["start"], c["visual_kind"]) for c in cs])

# repetitive weak traversal (silent source, so picture evidence is used) is deduplicated
REP1 = ev("impact", 800, 806, score=75, impact=True, evidence=["bright flash"])
REP2 = ev("impact", 815, 821, score=72, impact=True, evidence=["bright flash"])
rep = cand([REP1, REP2])
check("repetitive traversal in one stretch becomes one Short", len(rep) == 1, [(c["start"], c["end"]) for c in rep])

# a transition that leads into a discovery / a fight keeps its lead-in
DISC2 = ev("discovery", 900, 905, score=60, evidence=["new area"])
LEAD_SCENE = ev("combat", 908, 909, score=65, evidence=["scene cut"])
lead = cand([SND, DISC2, LEAD_SCENE])
check("a transition leading into a discovery is kept with its lead-in",
      any(c["visual_kind"] == "discovery" and c["end"] >= 905 for c in lead)
      and any(c["visual_kind"] == "combat" and c["start"] <= 905 and c["end"] >= 909 for c in lead),
      [(c["start"], c["end"], c["visual_kind"]) for c in lead])
ambush = ev("impact", 1005, 1007, score=78, impact=True, audio={"t": 1006, "score": 0.6},
            evidence=["bright flash", "deep boom"])
pre = ev("combat", 1000, 1001, score=65, evidence=["scene cut"])
lead2 = cand([SND, pre, ambush])
check("a transition leading into a fight keeps its lead-in, and an ambush is kept",
      any(c["start"] <= 1005 and c["end"] >= 1007 for c in lead2), [(c["start"], c["end"]) for c in lead2])
far = ev("combat", 1200, 1201, score=60, evidence=["scene cut"])
check("a transition far from any fight is still rejected",
      not any(1195 <= c["start"] <= 1205 for c in cand([SND, far])), [(c["start"], c["visual_kind"]) for c in cand([SND, far])])
check("important dialogue stays eligible", len(cand([SND, DIALOGUE])) == 2)
# a HUD/menu results screen next to a real fight is still not a victory (it has no sound of its own)
NEAR_FIGHT = fight(250, n=3, step=7, dur=2)
HUD_VIC_NEAR = ev("victory", 272, 278, score=90, victory=True, hud=True,
                  evidence=["on-screen text changed", "quiet results screen"])
check("a menu result next to a fight is still rejected",
      not any(c["visual_kind"] == "victory" for c in cand(NEAR_FIGHT + [HUD_VIC_NEAR])),
      [c["visual_kind"] for c in cand(NEAR_FIGHT + [HUD_VIC_NEAR])])

# ---- empty walking / random weapon testing (real 10-minute job: 294.2 HUD walk, 347.5 sword burst) ----
WALK = ev("combat", 700, 706, score=75, evidence=["sustained action"])
SWING = ev("impact", 800, 801.5, score=80, impact=True, evidence=["bright flash"])
check("empty walking far from any fight is rejected",
      not any(695 <= c["start"] <= 710 for c in cand([SND, WALK])),
      [(c["start"], c["visual_kind"]) for c in cand([SND, WALK])])
check("an isolated sword swing far from any fight is rejected",
      not any(795 <= c["start"] <= 810 for c in cand([SND, SWING])), [(c["start"], c["visual_kind"]) for c in cand([SND, SWING])])
WALK_INTO = ev("combat", 96, 99, score=60, evidence=["sustained action"])
check("walking towards a real fight is kept as context",
      any(c["start"] <= 100 for c in cand(BOSS + [WALK_INTO])), [(c["start"], c["end"]) for c in cand(BOSS + [WALK_INTO])])
SWING_HIT = ev("impact", 400, 402, score=80, impact=True, audio={"t": 401, "score": 0.6},
               evidence=["bright flash", "deep boom"])
check("a sword attack connecting with an enemy (sound) is retained",
      any(c["start"] <= 400 and c["end"] >= 402 for c in cand([SND, SWING_HIT])), [(c["start"], c["end"]) for c in cand([SND, SWING_HIT])])
check("repeated attacks during an actual fight are retained",
      len([c for c in cand(fight(500, n=5, step=6))]) >= 3, [(c["start"], c["end"]) for c in cand(fight(500, n=5, step=6))])
DODGE = ev("combat", 506, 508, score=60, evidence=["sustained action"])
check("dodging/repositioning during a sound-backed fight is kept",
      any(c["start"] <= 506 and c["end"] >= 508 for c in cand(fight(500, n=5, step=6) + [DODGE])),
      [(c["start"], c["end"]) for c in cand(fight(500, n=5, step=6) + [DODGE])])
QUIET_FIGHT = [ev("impact", 900, 902, score=70, impact=True, evidence=["bright flash"]),
               ev("impact", 906, 908, score=70, impact=True, evidence=["bright flash"]),
               ev("impact", 912, 914, score=70, impact=True, evidence=["bright flash"])]
check("quiet combat with enough visual evidence is still eligible",
      len(cand([SND] + QUIET_FIGHT)) >= 1, [(c["start"], c["end"]) for c in cand([SND] + QUIET_FIGHT)])
# silent source: isolated weapon testing is rejected, a sustained burst stays eligible
silent_swing = [ev("impact", 600, 601.5, score=80, impact=True, evidence=["bright flash"])]
check("silent random weapon testing (isolated swings) is rejected", cand(silent_swing) == [])
SILENT_BURST = [ev("impact", 620, 626, score=80, impact=True, evidence=["bright flash"])]
check("a sustained silent burst stays eligible", len(cand(SILENT_BURST)) >= 1)
# repetition control among weak movement
REP_A = ev("impact", 700, 706, score=75, impact=True, evidence=["bright flash"])
REP_B = ev("impact", 715, 721, score=72, impact=True, evidence=["bright flash"])
check("repetitive weak movement becomes one Short", len(cand([REP_A, REP_B])) == 1,
      [(c["start"], c["end"]) for c in cand([REP_A, REP_B])])
# the real job's exact suspect events (no audio, 22-25 s from the nearest sound-backed fight)
REAL_WALK = ev("combat", 294.2, 297.0, score=64, hud=True, evidence=["on-screen text changed"])
REAL_SWORD = ev("impact", 347.5, 354.5, score=74, impact=True, evidence=["bright flash"])
check("the real job's walking clip is not selected",
      not any(290 <= c["start"] <= 305 for c in cand([SND, REAL_WALK])), [(c["start"], c["visual_kind"]) for c in cand([SND, REAL_WALK])])
check("the real job's sword-testing clip is not selected",
      not any(340 <= c["start"] <= 360 for c in cand([SND, REAL_SWORD])), [(c["start"], c["visual_kind"]) for c in cand([SND, REAL_SWORD])])

# ---- the exact false positive: "The Impact Was Insane" (clip01 318.75-333.75 in job 004432) ----
# A 2 s flash + HUD text + cinematic boom, isolated (nearest other event 22 s away): a scene
# transition padded to 15 s with walking, not a combat impact.
FP = ev("impact", 322.8, 324.8, score=79, impact=True, hud=True,
        audio={"t": 323.0, "score": 0.6}, evidence=["bright flash", "on-screen text changed"])
FP_NEIGHBOURS = [ev("combat", 294.2, 297.0, score=64, hud=True, evidence=["on-screen text changed"]),
                 ev("impact", 347.5, 354.5, score=74, impact=True, evidence=["bright flash"])]
check("the real false-positive transition event is rejected",
      not any(318 <= c["start"] <= 334 for c in cand([FP] + FP_NEIGHBOURS)),
      [(c["start"], c["end"], c["visual_kind"]) for c in cand([FP] + FP_NEIGHBOURS)])
# a genuine isolated hit (picture flash + sound, no transition markers) is still a short centred Short
LONE_HIT = ev("impact", 400, 402, score=80, impact=True, audio={"t": 401, "score": 0.6},
              evidence=["bright flash", "deep boom"])
check("a genuine lone hit survives the isolation rule",
      any(c["start"] <= 400 and c["end"] >= 402 for c in cand([LONE_HIT])),
      [(c["start"], c["end"]) for c in cand([LONE_HIT])])
# an ambient/cinematic boom with no picture flash is not a highlight
AMBIENT = ev("impact", 540.2, 543.8, score=58, impact=True, audio={"t": 542, "score": 0.5},
             evidence=["deep boom"])
check("a cinematic boom with no picture flash is rejected",
      not any(538 <= c["start"] <= 546 for c in cand([AMBIENT])), [(c["start"], c["visual_kind"]) for c in cand([AMBIENT])])

print("\nALL PASSED" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)