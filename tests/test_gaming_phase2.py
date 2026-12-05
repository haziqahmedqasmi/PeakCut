"""Phase 2: footsteps and still screens out of Shorts, complete boss encounters, safe pronouns.

Built from the real 80-minute Phantom Blade Zero job:
  * a footstep / menu whoosh is a *movement* sound, not a hit, and never becomes a Short on its own;
  * a still screen (map, menu) does not make the stretch around it a fight, and a burst that is mostly
    somebody talking is a cutscene rather than combat;
  * a measured victory that is not sitting in a fight (a menu card, a cutscene) is not a win, while a
    real win and quiet combat with visual evidence stay;
  * one boss fight is not cut in half by a cinematic pause after a victory — a *loading screen* is
    what starts a new encounter;
  * the introduction and the aftermath around a fight are gathered in, and a quiet minute inside a
    fight is a pause, not a death;
  * titles never carry a pronoun the audio does not support: unsure goes neutral, disagreement goes
    neutral, and nothing is ever flipped to the other gender.

Synthetic events and tones only. None of this proves accuracy on real games or real voices; the real
evidence lives in the job files.
"""
import os
import re
import sys
import tempfile

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-phase2-")
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_GAMING="1")
sys.path.insert(0, ".")

import numpy as np  # noqa: E402

from studio import audioevents, highlights, signalintel, titles, voice  # noqa: E402
from studio.gaming import encounters  # noqa: E402

fails = []


def check(name, ok, x=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {x}" if x and not ok else ""))
    ok or fails.append(name)


def ev(kind, a, b, **kw):
    d = {"kind": kind, "start": a, "end": b, "score": kw.pop("score", 70),
         "evidence": kw.pop("evidence", [])}
    d.update(kw)
    return d


def cand(events, words=None, **kw):
    return highlights.candidates(events, 3000, 15, 60, game="phantombladezero", words=words, **kw)


# ---------------------------------------------------------------- audio: a footstep is not a hit
def tone(f0, secs, rate=16000, amp=12000, click=False):
    t = np.arange(int(rate * secs)) / rate
    x = 0.5 * np.sin(2 * np.pi * f0 * t) + 0.25 * np.sin(4 * np.pi * f0 * t)
    x *= 0.6 + 0.4 * np.abs(np.sin(2 * np.pi * 2.5 * t))
    if click:                       # a short sharp rise: a footfall, not a held note
        x[: int(rate * 0.01)] *= np.linspace(0, 4, int(rate * 0.01))
    return (x * amp).astype(np.int16)


def hits(pcm):
    return audioevents.events(np.asarray(pcm, dtype=np.int16), offset=0.0)


# a quiet, dull transient: a footstep in an empty room (a short low-energy burst, not a weapon hit)
def scuff(dur=0.06, amp=9000, lam=80.0, rate=16000, seed=7):
    n = int(rate * dur)
    t = np.arange(n) / rate
    rng = np.random.default_rng(seed)
    return (rng.normal(0, 1, n) * np.exp(-t * lam) * amp).astype(np.int16)


foot = np.zeros(16000 * 4, dtype=np.int16)
for i in range(8):
    a = int((0.3 + i * 0.45) * 16000)
    s = scuff()
    foot[a:a + s.size] = s[: max(0, foot.size - a)]
fh = hits(foot)
check("a footstep is detected but flagged as movement, not a hit",
      fh and all(h.get("movement") for h in fh), fh[:3])
check("a movement sound never claims to be a boom",
      fh and all("deep boom" not in h["evidence"] for h in fh),
      [h["evidence"] for h in fh[:3]])
check("a movement sound never becomes a Short on its own",
      highlights.add_audio_only([], fh) == [], highlights.add_audio_only([], fh))

# a real hit: loud and crisp
fight = np.zeros(16000 * 4, dtype=np.int16)
rng = np.random.default_rng(3)
for i in range(5):
    a = int((0.4 + i * 0.7) * 16000)
    burst = (rng.normal(0, 1, 2400) * 20000).astype(np.int16)
    fight[a:a + 2400] = burst
ch = hits(fight)
check("a loud, crisp hit counts as combat sound",
      ch and not any(h.get("movement") for h in ch), ch[:3])
check("a real hit still becomes an off-screen moment",
      highlights.add_audio_only([], ch) != [], highlights.add_audio_only([], ch))

# a boom has to be loud, not merely slow: a menu whoosh is quiet and dull
menu = np.zeros(16000 * 3, dtype=np.int16)
for i in range(4):
    s = scuff(dur=0.12, amp=3500, lam=40.0, seed=11 + i)
    a = int((0.3 + i * 0.6) * 16000)
    menu[a:a + s.size] = s[: max(0, menu.size - a)]
mh = hits(menu)
check("a quiet slow sound is movement, never a deep boom",
      mh and all(h.get("movement") and "deep boom" not in h["evidence"] for h in mh),
      [(h["evidence"], h.get("loud"), h.get("crisp")) for h in mh[:3]])

# ---------------------------------------------------------------- Shorts: still screens and talk
SND = ev("impact", 2000, 2003, score=80, impact=True, audio={"t": 2001, "score": 0.6, "crisp": 0.05},
         evidence=["bright flash", "deep boom"])
MAP1 = ev("combat", 100, 105, score=79, impact=True, quiet=True, evidence=["bright flash"])
MAP2 = ev("combat", 110, 115, score=83, impact=True, quiet=True, evidence=["bright flash"])
MAP3 = ev("impact", 117, 120, score=70, impact=True, quiet=True, evidence=["quiet movement sound"],
          audio={"t": 118, "score": 0.3, "crisp": 0.006, "movement": True})
cs = cand([SND, MAP1, MAP2, MAP3])
check("a still screen (map, menu) makes no Short",
      not any(95 <= c["start"] <= 125 for c in cs), [(c["start"], c["visual_kind"]) for c in cs])

# a map's non-quiet sibling cannot hide behind the quiet ones: with the quiet members out of the
# context, the remaining burst is one soundless event with no fight around it
MAP4 = ev("combat", 110, 115, score=83, impact=True, evidence=["bright flash"])
cs = cand([SND, MAP1, MAP3, MAP4])
check("a soundless burst with no fight context after the still screens are out is not a Short",
      not any(95 <= c["start"] <= 125 for c in cs), [(c["start"], c["visual_kind"]) for c in cs])

# somebody talking over the picture is a cutscene, not combat — but only when there is no fight
# around it, so a streamer commentating over real combat keeps their clips
TALK = [ev("impact", 500 + i * 6, 503 + i * 6, score=75, impact=True,
           evidence=["bright flash", "on-screen text changed"]) for i in range(2)]
talk_words = [{"w": "and", "s": 500 + i * 6, "e": 505 + i * 6} for i in range(3)]
cs = cand([SND] + TALK, words=talk_words)
check("a burst that is mostly somebody talking is not a combat Short",
      not any(495 <= c["start"] <= 525 for c in cs), [(c["start"], c["visual_kind"]) for c in cs])

# a victory needs a fight in front of it: a menu card and a cutscene card are not wins
MENU_VIC = ev("victory", 700, 706, score=91, victory=True, hud=True,
              audio={"t": 703, "score": 0.3, "crisp": 0.008, "movement": True},
              evidence=["bright flash", "on-screen text changed", "quiet results screen"])
FAR_VIC = ev("victory", 900, 907, score=90, victory=True, hud=True,
             audio={"t": 903, "score": 0.6, "crisp": 0.04},
             evidence=["bright flash", "on-screen text changed", "quiet results screen"])
FAR_NEAR = ev("impact", 960, 962, score=75, impact=True, audio={"t": 961, "score": 0.6, "crisp": 0.05},
              evidence=["bright flash", "deep boom"])
cs = cand([SND, MENU_VIC, FAR_VIC, FAR_NEAR])
check("a victory with only a menu sound is not a win",
      not any(c["visual_kind"] == "victory" and 695 <= c["start"] <= 710 for c in cs),
      [(c["start"], c["visual_kind"]) for c in cs])
check("a sound-backed victory away from any fight is not a win",
      not any(c["visual_kind"] == "victory" and 895 <= c["start"] <= 910 for c in cs),
      [(c["start"], c["visual_kind"]) for c in cs])

# ...while the real things stay
FIGHT = [ev("impact", 1000 + i * 7, 1002 + i * 7, score=80, impact=True,
            audio={"t": 1001 + i * 7, "score": 0.6, "crisp": 0.05},
            evidence=["bright flash", "deep boom"]) for i in range(5)]
REAL_VIC = ev("victory", 1045, 1050, score=88, victory=True,
              audio={"t": 1046, "score": 0.7, "crisp": 0.05},
              evidence=["bright flash", "quiet results screen", "deep boom"])
QUIET_FIGHT = [ev("impact", 1500 + i * 6, 1502 + i * 6, score=72, impact=True,
                  evidence=["bright flash"]) for i in range(3)]
cs = cand(FIGHT + [REAL_VIC, SND] + QUIET_FIGHT)
check("a sound-backed victory inside a fight is still a high-ranked Short",
      any(c["visual_kind"] == "victory" and c["score"] >= 85 for c in cs),
      [(c["start"], c["score"]) for c in cs if c["visual_kind"] == "victory"])
check("quiet combat with enough visual evidence is still eligible",
      any(1495 <= c["start"] <= 1520 for c in cs), [(c["start"], c["visual_kind"]) for c in cs])
check("genuine combat with sound is still selected",
      any(995 <= c["start"] <= 1040 for c in cs), [(c["start"], c["visual_kind"]) for c in cs])

# ---------------------------------------------------------------- Full Encounter: one fight, one video
def cluster(a0, n=5, step=12, dur=6, kind="combat", score=70):
    return [ev(kind, a0 + i * step, a0 + i * step + dur, score=score, evidence=["sustained action"])
            for i in range(n)]


# the real failure: a measured "victory" (a quiet detailed screen) followed by a 38 s cinematic pause
# used to cut one boss fight into two Full Encounter videos
fight_a = cluster(1000, n=5, step=14, dur=8)
late_vic = ev("victory", 1078, 1082, score=80, evidence=["quiet results screen"])
fight_b = cluster(1120, n=4, step=16, dur=8)
win = ev("victory", 1200, 1205, score=90, evidence=["quiet results screen"])
_child, atts, encs = encounters.build(fight_a + [late_vic] + fight_b + [win], 1500)
check("a cinematic pause after a victory does not split one boss fight",
      len(encs) == 1 and encs[0]["start"] <= 1000 and encs[0]["end"] >= 1205,
      [(e["start"], e["end"]) for e in encs])

# ...but a loading screen in the gap does (that is a new area, not the same fight)
fades = [ev("screen_fade", 1085, 1094, confidence=0.6, evidence=["screen went dark for 9.0s"])]
_child2, _a2, enc2 = encounters.build(fight_a + [late_vic] + fades + fight_b + [win], 1500)
check("a loading screen after a victory starts a new encounter",
      len(enc2) == 2, [(e["start"], e["end"]) for e in enc2])

# ...and two bosses far apart are still two videos
_child3, _a3, enc3 = encounters.build(cluster(100) + [ev("victory", 175, 180, score=90)]
                                       + cluster(600) + [ev("victory", 675, 680, score=90)], 800)
check("a victory and a real gap still give two encounters",
      len(enc3) == 2, [(e["start"], e["end"]) for e in enc3])

# the introduction and the aftermath are gathered in, bounded by the transcript and the picture
rows = []
for t in range(0, 600, 10):
    # still (a cinematic) only across the introduction; ordinary travel moves
    still = 240 <= t < 300
    rows.append({"t": float(t), "bright": 100.0, "dark": 0.0,
                 "motion": 1.0 if still else 12.0, "edge": 4.0, "cut": 0.1})
dig = {"v": 1, "bucket": 10.0, "fps": 1.0, "duration": 600.0, "rows": rows}
intro_words = [{"w": "wait", "s": 250.0 + i, "e": 250.5 + i} for i in range(40)]   # talking 250-290
ev4 = cluster(300, n=4, step=12, dur=6) + [ev("victory", 370, 375, score=90)]
_child4, _a4, enc4 = encounters.build(ev4, 600, digest=dig, words=intro_words)
check("the introduction in front of the fight is kept",
      enc4 and enc4[0]["start"] <= 250, enc4 and enc4[0]["start"])
_child5, _a5, enc5 = encounters.build(cluster(100, n=4, step=12, dur=6), 600, digest=dig, words=[])
check("ordinary travel in front of a fight is not swallowed",
      enc5 and enc5[0]["start"] >= 100, enc5 and enc5[0]["start"])

# a quiet minute inside a fight is a pause, not a death
_child6, atts6, _enc6 = encounters.build(cluster(100, n=6, step=40, dur=8), 600)
check("pauses without a scene break are not invented deaths",
      len(atts6) == 1 and atts6[0]["outcome"] == "unknown"
      and not any(a.get("death") for a in atts6),
      [(a["start"], a["end"], a["outcome"], a.get("death")) for a in atts6])

# a completed fight is preferred when only a few can be rendered
done = {"id": "a", "start": 0.0, "end": 400.0, "support": 0.8, "won": True}
half = {"id": "b", "start": 500.0, "end": 900.0, "support": 0.8, "won": False}
picks = encounters.auto_select([half, done], cap=1, min_support=0.5)
check("a finished boss fight is rendered before an unfinished one at the same support",
      picks and picks[0]["id"] == "a", picks)
# ...and a stretch of map with no real hit in it never outranks a fight that has one
travel = {"id": "t", "start": 0.0, "end": 900.0, "support": 0.9, "won": True, "sound": False}
boss = {"id": "f", "start": 1000.0, "end": 1400.0, "support": 0.7, "won": True, "sound": True}
picks = encounters.auto_select([travel, boss], cap=2, min_support=0.5)
check("an encounter with no real hit in it is not rendered in front of a fight",
      picks and picks[0]["id"] == "f", picks)
check("a silent recording (no sound-backed encounter at all) still renders its best",
      encounters.auto_select([dict(travel, sound=False), dict(boss, sound=False)],
                             cap=1, min_support=0.5),
      encounters.auto_select([dict(travel, sound=False), dict(boss, sound=False)],
                             cap=1, min_support=0.5))
# a stretch whose picture is mostly still (the real map/menu encounter, 0.64 still) is not rendered
still_screen = {"id": "m", "start": 0.0, "end": 220.0, "support": 0.7, "won": True,
                "sound": True, "still": 0.64}
picks = encounters.auto_select([still_screen, boss], cap=2, min_support=0.5)
check("an encounter that is mostly a still screen is not rendered",
      picks and all(p["id"] != "m" for p in picks), picks)
# a longer fight that never ends does not take the slot from a complete one
unfinished = {"id": "u", "start": 0.0, "end": 900.0, "support": 0.95, "won": False, "sound": True}
picks = encounters.auto_select([unfinished, boss], cap=1, min_support=0.5)
check("a complete fight is rendered before a longer unfinished one",
      picks and picks[0]["id"] == "f", picks)

# ---------------------------------------------------------------- voice and titles
def speak(f0, secs=3.0, rate=16000):
    return tone(f0, secs, rate=rate)


fem = voice.presentation(speak(210))
masc = voice.presentation(speak(100))
mixed = voice.presentation(np.concatenate([speak(100, 2.0), speak(210, 2.0)]))
check("a clearly higher pitch reads as a feminine-sounding voice",
      fem["label"] == "feminine" and fem["confidence"] >= 0.75, fem)
check("a clearly lower pitch reads as a masculine-sounding voice",
      masc["label"] == "masculine" and masc["confidence"] >= 0.75, masc)
check("two pitch masses are reported as more than one speaker and stay unsure",
      mixed["speakers"] == 2 and mixed["label"] == "uncertain", mixed)
check("silence says nothing at all",
      voice.presentation(np.zeros(16000, dtype=np.int16))["label"] == "uncertain")

# the estimate has to come from the clip's own window, not from some other stretch of the video
two_speakers_audio = np.concatenate([speak(100, 4.0), speak(220, 4.0)])   # 0-4 s low, 4-8 s high
check("the estimate is read from the clip's own window",
      voice.for_span(two_speakers_audio, 0.5, 3.5)["label"] == "masculine"
      and voice.for_span(two_speakers_audio, 4.5, 7.5)["label"] == "feminine",
      (voice.for_span(two_speakers_audio, 0.5, 3.5), voice.for_span(two_speakers_audio, 4.5, 7.5)))
check("a window with no speech in it says nothing",
      voice.for_span(two_speakers_audio, 9.0, 12.0)["label"] == "uncertain")

BAD = "He defeats the final boss!"
check("no voice estimate means neutral wording",
      titles.apply(BAD, None) == "They defeat the final boss!", titles.apply(BAD, None))
check("an unsure voice means neutral wording",
      titles.apply(BAD, {"label": "feminine", "confidence": 0.4, "speakers": 1})
      == "They defeat the final boss!")
check("more than one speaker means neutral wording",
      titles.apply(BAD, {"label": "masculine", "confidence": 0.9, "speakers": 2})
      == "They defeat the final boss!")
check("a confident feminine-sounding voice never gets a masculine pronoun",
      not re.search(r"\bhe\b", titles.apply(BAD, fem), re.I), titles.apply(BAD, fem))
check("a confident masculine-sounding voice keeps a matching pronoun",
      titles.apply(BAD, masc) == BAD, titles.apply(BAD, masc))
check("a confident voice never flips a pronoun to the other gender",
      titles.apply("She gets destroyed!", masc) == "They get destroyed!",
      titles.apply("She gets destroyed!", masc))
check("possessives and objects go neutral too",
      titles.apply("His master held back and he told her", None)
      == "Their master held back and they told them",
      titles.apply("His master held back and he told her", None))
check("the verb still agrees with a neutral subject",
      titles.apply("He wins the fight", None) == "They win the fight",
      titles.apply("He wins the fight", None))
check("a title in another language is left alone",
      titles.apply("Il a gagné la course", None) == "Il a gagné la course")

print("\nALL PASSED" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
