"""Candidates hold the moment: boundaries, dedupe, and words that are earned by evidence."""
import os
import sys
import tempfile

os.environ.setdefault("PEAKCUT_DATA", tempfile.mkdtemp(prefix="pc-highlights-"))
sys.path.insert(0, ".")

from studio import highlights

fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


ev = [{"kind": "combat", "start": 100, "end": 108, "peak": 104, "score": 72, "evidence": ["sustained action"]}]
c = highlights.candidates(ev, 600, 15, 60)[0]
check("the clip starts before the action", c["start"] < 100, True)
check("and ends after it", c["end"] > 108, True)
check("it is never shorter than the minimum", c["end"] - c["start"] >= 15, True)
check("it is never longer than the maximum", c["end"] - c["start"] <= 60, True)
check("a generic burst does not claim a boss", "boss" in c["title"].lower(), False)
check("the reason is the measured evidence", c["reason"], "sustained action")
typed = highlights.candidates(ev, 600, 15, 60, game="Hollow Knight: Silksong")[0]
check("a game typed by the person names the clip", "Hollow Knight" in typed["title"], True)
check("...and gives its own tag even when PeakCut did not know it", "HollowKnightSilksong" in typed["hashtags"], True)
check("no captions on a silent clip", c["captions"], False)
check("the clip is marked visual", c["visual"], True)

near_end = highlights.candidates([{"kind": "combat", "start": 590, "end": 599, "peak": 595, "score": 60,
                                  "audio": {"t": 595, "score": 0.5}, "evidence": ["sharp, loud sound"]}], 600, 15, 60)
check("a moment at the very end stays inside the video", all(x["end"] <= 600 for x in near_end), True)
check("...and is still long enough", all(x["end"] - x["start"] >= 15 for x in near_end), True)

long = highlights.candidates([{"kind": "combat", "start": 100, "end": 200, "peak": 180, "score": 80}], 600, 20, 40)[0]
check("a very long fight becomes one maximum-length clip", 20 <= long["end"] - long["start"] <= 40, True)
check("...around the strongest moment", long["start"] < 180 < long["end"], True)

a = {"start": 10, "end": 30, "score": 60}
b = {"start": 20, "end": 40, "score": 90}
picked = highlights.choose([a, b], limit=5)
check("two overlapping moments become one clip", len(picked), 1)
check("the stronger one is kept", picked[0]["start"], 20)
check("a clip that overlaps an existing one is left out", highlights.choose([a], existing=[b]), [])

victory = {"start": 100, "end": 106, "kind": "victory", "score": 72, "victory": True,
           "evidence": ["results screen", "deep boom"], "audio": {"t": 103, "score": 0.6}}
weak = {"start": 300, "end": 310, "kind": "action", "score": 45, "evidence": ["slight movement"]}
ranked = highlights.candidates([victory, weak], 600, 15, 60)
check("a sound-backed victory outranks a weak moment", ranked[0]["visual_kind"], "victory")
check("the victory carries the right category", ranked[0]["category"], "clutch")
check("a silent results screen alone is a menu, not a Short",
      highlights.candidates([{"start": 100, "end": 106, "kind": "victory", "score": 72,
                              "victory": True, "evidence": ["results screen"]}], 600, 15, 60), [])

hit = {"t": 104, "kind": "explosion", "score": 0.7, "evidence": ["deep boom"]}
fused = highlights.with_audio(ev, [hit])[0]
check("a sharp sound near the peak is attached", fused["audio"]["kind"], "explosion")
check("...and is named as evidence", any("boom" in e for e in fused["evidence"]), True)
strongest = highlights.with_audio(ev, [{"t": 103.8, "score": 0.2, "evidence": ["weak"]},
                                       {"t": 104.1, "score": 0.9, "evidence": ["strong"]}])[0]
check("the strongest nearby sound is the one kept", strongest["audio"]["score"], 0.9)
check("a bad event cannot break the whole list", highlights.candidates([None], 600), [])
check("a zero-length video makes no clip", highlights.candidates(ev, 0), [])
check("a sound far from it is not attached", highlights.with_audio(ev, [{"t": 300, "evidence": ["x"]}])[0].get("audio"),
      None)
only = highlights.add_audio_only([], [{"t": 50, "kind": "impact", "score": 0.8, "evidence": ["sharp sound"]}])
check("a sharp sound with no picture event is still a moment", len(only), 1)
check("...and is marked as sound", only[0]["source"], "sound")

print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
