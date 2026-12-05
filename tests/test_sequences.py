"""First-class sequences: story chapters, journeys, gauntlets, independent outputs and honest Shorts.

The golden and story checks use the real Phantom Blade Zero job data when it is present (read-only).
The synthetic checks prove the plumbing and the no-OCR fallback; they do not claim real-footage accuracy.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, ".")
from studio import highlights, signalintel
from studio.gaming import context, encounters, profiles, schema, sequences, timeline
from studio.gaming import genres

fails = []


def check(name, ok, x=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {x}" if x and not ok else ""))
    ok or fails.append(name)


# ---------------------------------------------------------------- schema + timeline
seq = schema.new_sequence("story_chapter", "Mountain Journey", 300, 540, confidence=0.6,
                          evidence=["dialogue"], events=["ev1"], shared=["ev1"])
check("a sequence has a stable id, kind, span and shared-event list",
      seq["id"].startswith("seq_") and seq["kind"] == "story_chapter" and seq["duration"] == 240.0
      and seq["events"] == ["ev1"] and seq["shared"] == ["ev1"], seq)
tl = schema.new_timeline("job", duration=600)
timeline.add_sequence(tl, seq)
check("sequences are stored in the timeline", len(tl["sequences"]) == 1, tl["sequences"])
timeline.correct(tl, seq["id"], "title", "The Mountain Journey")
check("a sequence title can be corrected with an audit trail",
      tl["sequences"][0]["title"] == "The Mountain Journey" and tl["sequences"][0]["corrections"], tl["sequences"][0])
check("the timeline summary counts sequences",
      schema.summary(tl)["sequences"] == 1 and schema.summary(tl)["sequence_kinds"]["story_chapter"] == 1,
      schema.summary(tl))

# ---------------------------------------------------------------- context classifier
dig = {"bucket": 10.0, "rows": [
    {"t": 0, "bright": 120, "dark": 0.0, "motion": 0.0, "cut": 0.0},
    {"t": 10, "bright": 120, "dark": 0.0, "motion": 22.0, "cut": 0.2},
    {"t": 20, "bright": 120, "dark": 0.0, "motion": 2.0, "cut": 0.1},
    {"t": 30, "bright": 2, "dark": 0.9, "motion": 0.5, "cut": 0.0},
]}
ctx = context.classify([{"kind": "combat", "start": 10, "end": 20, "score": 70}],
                       [{"w": "x", "s": 20, "e": 27}, {"w": "x", "s": 27, "e": 30}], dig, 40)
labels = [x["context"] for x in ctx]
check("context separates menu, combat, dialogue and loading",
      labels[:4] == ["menu", "combat", "cutscene", "loading"], ctx)
check("context lookup works", context.at(ctx, 15) == "combat" and context.at(ctx, 35) == "loading", ctx)

# ---------------------------------------------------------------- independent output caps
bosses = [schema.new_sequence("boss_encounter", f"B{i}", i * 100, i * 100 + 60, confidence=0.8) for i in range(5)]
stories = [schema.new_sequence("story_chapter", f"S{i}", 500 + i * 100, 560 + i * 100, confidence=0.8) for i in range(5)]
picked = sequences.select_outputs(bosses + stories, caps={"boss": 2, "story": 3})
check("boss and story caps are independent", (len(picked["boss"]), len(picked["story"])) == (2, 3),
      (len(picked["boss"]), len(picked["story"])))
check("a story sequence is never typed as a boss",
      all(sequences.output_type(s) == "story" for s in stories)
      and all(sequences.output_type(b) == "boss" for b in bosses), picked)

# ---------------------------------------------------------------- honest Shorts gate
def clip(kind, a, b, *, score=80, audio=False, evidence=(), words=()):
    c = {"kind": kind, "start": a, "end": b, "score": score, "evidence": list(evidence)}
    if audio:
        c["audio"] = {"t": (a + b) / 2, "score": 0.7, "crisp": 0.05}
    c["_words"] = list(words)
    return c


menu_win = clip("victory", 0, 10, score=98, evidence=["quiet results screen"])
ok, why = highlights.quality_verdict(menu_win, events=[])
check("a quiet results/menu card is not a clean-win Short", not ok, why)
talk_words = [{"w": "x", "s": 20 + i, "e": 21 + i} for i in range(10)]
talk = clip("impact", 20, 30, score=90)
ok, why = highlights.quality_verdict(talk, events=[], words=talk_words)
kept_talk, _ = highlights.filter_outputs([talk], events=[], words=talk_words)
check("dialogue is kept as story, never labelled as combat",
      ok and kept_talk and kept_talk[0]["kind"] == "dialogue" and kept_talk[0].get("story"),
      (kept_talk, why))
fight = clip("impact", 40, 46, score=82, audio=True, evidence=["bright flash"])
ok, why = highlights.quality_verdict(fight, events=[])
check("a sound-backed combat moment survives", ok, why)
a = clip("dialogue", 100, 120, score=70, words=[{"w": "x", "s": 100 + i, "e": 101 + i} for i in range(20)])
b = clip("dialogue", 106, 126, score=60, words=[{"w": "x", "s": 106 + i, "e": 107 + i} for i in range(20)])
kept, removed = highlights.dedupe_story_clips([a, b])
check("duplicate conversation twins collapse to one", len(kept) == 1 and len(removed) == 1, (kept, removed))
trace = highlights.selection_trace([menu_win, fight], [fight], events=[])
check("the selection trace explains a dropped candidate",
      any(x["accepted"] is False and "results" in x["reason"] for x in trace)
      and any(x["accepted"] is True for x in trace), trace)
stories_short = sequences.story_shorts([schema.new_sequence("story_chapter", "The Farewell", 540, 857, confidence=0.6)])
check("story Shorts are story-labelled, never action", stories_short and stories_short[0]["story"]
      and stories_short[0]["kind"] == "dialogue", stories_short)

# ---------------------------------------------------------------- universal profiles
p = profiles.select(game="phantombladezero")
check("an unknown-name alias resolves to the Phantom Blade Zero soulslike profile",
      p.get("game") == "Phantom Blade Zero" and p.get("genre") == "soulslike", p)
p = profiles.select(game="The Last of Us")
check("The Last of Us is an open-world/story profile", p.get("genre") == "open_world", p)
p = profiles.select(game="A Game PeakCut Has Never Seen")
check("an unknown game falls back to generic, never an invented genre", p.get("genre") == "generic", p)
for key in ("soulslike", "battle_royale", "open_world", "shooter", "racing", "sports", "fighting",
            "survival_horror", "generic"):
    a = genres.get(key)
    out = a.analyze([], {"profile": {"genre": key}})
    check(f"the {key} analyzer is registered and handles empty evidence", isinstance(out, tuple) and len(out) == 3,
          out)


# ---------------------------------------------------------------- labelled sequences, no OCR
def labelled(kind, a, b):
    return schema.new_event(kind, a, b, score=70, evidence=[kind])


match_seqs = sequences.build([labelled("match_start", 0, 2), labelled("kill", 10, 12),
                              labelled("squad_wipe", 20, 22), labelled("match_end", 30, 32)],
                             100, digest=None, words=[], encounters=[], genre="battle_royale", game="PUBG")
check("a battle-royale match becomes one match sequence",
      any(s["kind"] == "match" for s in match_seqs), match_seqs)
round_seqs = sequences.build([labelled("perfect_round", 0, 3), labelled("knockout", 20, 23)],
                             100, digest=None, words=[], encounters=[], genre="fighting", game="Tekken")
check("fighting rounds become a round sequence",
      any(s["kind"] == "round" for s in round_seqs), round_seqs)
race_seqs = sequences.build([labelled("lap", 0, 2), labelled("overtake", 20, 23), labelled("finish", 40, 43)],
                            100, digest=None, words=[], encounters=[], genre="racing", game="Forza")
check("a race becomes a race sequence",
      any(s["kind"] == "race" for s in race_seqs), race_seqs)
mission_seqs = sequences.build([labelled("mission", 0, 4), labelled("mission_complete", 40, 44)],
                               100, digest=None, words=[], encounters=[],
                               genre="open_world", game="Red Dead Redemption 2")
check("a mission becomes a story mission sequence",
      any(s["kind"] == "mission" for s in mission_seqs), mission_seqs)

# ---------------------------------------------------------------- real job evidence
base = Path("data/users/u_local/jobs/20261205-132628-7896ca9016")
if base.is_dir() and (base / "gaming.json").is_file() and (base / "words.json").is_file():
    g = json.loads((base / "gaming.json").read_text(encoding="utf-8"))
    words = json.loads((base / "words.json").read_text(encoding="utf-8"))
    events = [e for e in (g.get("events") or ()) if not e.get("parent")]
    digest = g.get("signal")
    encs = g.get("encounters") or []
    seqs = sequences.build(events, 4806.0, digest=digest, words=words, encounters=encs,
                           genre="soulslike", game="phantombladezero")
    by_kind = {}
    for s in seqs:
        by_kind.setdefault(s["kind"], []).append(s)

    gaunt = next((s for s in by_kind.get("gauntlet", []) if abs(s["start"] - 1470) < 8), None)
    check("the real gauntlet starts around 1470 and ends around 1914",
          gaunt and abs(gaunt["start"] - 1470) <= 8 and abs(gaunt["end"] - 1914) <= 8, gaunt)
    boss = by_kind.get("boss_encounter", [])
    golden = next((s for s in boss if abs(s["start"] - 2533.79) <= 1 and abs(s["end"] - 4498.42) <= 1), None)
    check("the golden remains a Boss Full Encounter with its exact span", golden is not None, boss)
    lady = next((s for s in boss if 1925 <= s["start"] <= 1950 and abs(s["end"] - 2418.1) <= 2), None)
    check("the Lady boss includes her reveal and ends at the death explosion", lady is not None, boss)
    check("enc01 and enc_bbcb are not Boss Full Encounters",
          not any(280 <= s["start"] <= 320 or 920 <= s["start"] <= 940 for s in boss), boss)
    story_titles = {s["title"]: s for s in by_kind.get("story_chapter", []) + by_kind.get("journey", [])
                    + by_kind.get("epilogue", [])}
    for title in ("Mountain Journey", "The Farewell", "The Summit", "Journey to the Final Battle", "Epilogue"):
        check(f"story progression keeps {title}", title in story_titles, sorted(story_titles))
    check("the pre-final story is not a boss sequence",
          not any(500 <= s["start"] <= 560 for s in boss), boss)
    check("the gauntlet and Long Tu story deliberately share an event",
          any(s.get("shared") for s in seqs if s["kind"] in ("gauntlet", "story_chapter")),
          [(s["kind"], s["start"], s.get("shared")) for s in seqs if s.get("shared")])
    picks = sequences.select_outputs(seqs)
    check("boss, gauntlet and story outputs are independent",
          len(picks["gauntlet"]) == 1 and len(picks["boss"]) >= 2 and len(picks["story"]) >= 3, picks)
    check("a story output is never the golden boss",
          all(not (abs(s["start"] - 2533.79) < 1) for s in picks["story"]), picks["story"])

    # Recovered fades: the stored digest has the three death buckets, and the golden attempt metadata
    # becomes three failed attempts plus the real win without moving the span.
    fades = signalintel.recover_screen_fades(digest)
    near = [f for f in fades if any(abs(f["start"] - t) < 12 for t in (2981, 3160, 3763))]
    check("the golden death fades can be recovered from the stored picture read", len(near) >= 3, fades)
    _c, atts, encs2 = encounters.build(events + fades, 4806.0, genre="soulslike",
                                       boss_name="Zui Shang", digest=digest, words=words)
    gold = next((e for e in encs2 if abs(e["start"] - 2533.79) <= 1 and abs(e["end"] - 4498.42) <= 1), None)
    gold_atts = [a for a in atts if gold and a["id"] in gold.get("attempts", [])]
    check("the golden span is unchanged with recovered fades", gold is not None, encs2)
    check("the golden now has three failed attempts and the real win",
          [a["outcome"] for a in gold_atts] == ["failed", "failed", "failed", "victory"]
          and abs(gold_atts[-1]["end"] - 4277.68) <= 0.5, gold_atts)
else:
    print("SKIP real job evidence: the job folder is not present on this machine")
    check("the real job fixture is optional in a fresh checkout", True)

print("\nALL PASSED" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
