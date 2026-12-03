"""The vision answer is checked before it changes anything: unknown games are ignored, weak labels are dropped,
and a measured moment keeps its score and boundaries when its label changes."""
import os
import sys
import tempfile

os.environ.setdefault("PEAKCUT_DATA", tempfile.mkdtemp(prefix="pc-visionai-"))
sys.path.insert(0, ".")
from unittest.mock import patch

from studio import visionai

fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


events = [
    {"kind": "combat", "start": 100, "end": 108, "peak": 104, "score": 84, "evidence": ["bright flash"]},
    {"kind": "combat", "start": 300, "end": 306, "peak": 303, "score": 70, "evidence": ["sustained action"]},
]
answer = {
    "game": "Sekiro: Shadows Die Twice",
    "confidence": 0.88,
    "evidence": ["the posture bar and a deathblow"],
    "events": [
        {"start": 100, "kind": "boss", "confidence": 0.9, "evidence": "a boss health bar"},
        {"start": 300, "kind": "parry", "confidence": 0.2, "evidence": "not clear"},
        {"start": 900, "kind": "kill", "confidence": 0.9, "evidence": "nowhere near a moment"},
    ],
}
images = [(jpg, "image/jpeg") for jpg in (b"a" * 2000, b"b" * 2000)]


def ask(prompt, schema, shown):
    ask.seen = (prompt, schema, shown)
    return answer, 123


with patch.object(visionai.ai, "ready", return_value=True), \
        patch.object(visionai.vision, "frame_jpegs", return_value=[(100.0, b"a" * 2000), (300.0, b"b" * 2000)]):
    got = visionai.classify("video.mp4", events, title="Sekiro blind run", ask=ask)

check("the frames are shown to the model", len(ask.seen[2]), 2)
check("the title is given to the model as data", "Sekiro blind run" in ask.seen[0], True)
check("the game is read", got["game"]["name"], "Sekiro: Shadows Die Twice")
check("its evidence is kept", any("posture" in e for e in got["game"]["evidence"]), True)
labelled = {round(e["start"]): e for e in got["events"]}
check("a confident label changes the kind", labelled[100]["kind"], "boss")
check("the measured score is not changed", labelled[100]["score"], 84)
check("the measured boundaries are not changed", (labelled[100]["start"], labelled[100]["end"]), (100, 108))
check("a weak label is dropped", labelled[300]["kind"], "combat")
check("a label far from any moment is dropped", len(got["events"]), 2)
check("the model's tokens are counted", got["tokens"], 123)

bad = {"game": "Unknown Game", "confidence": 0.99, "evidence": [], "events": "not a list"}
with patch.object(visionai.ai, "ready", return_value=True), \
        patch.object(visionai.vision, "frame_jpegs", return_value=[(1.0, b"x" * 2000)]):
    got2 = visionai.classify("v.mp4", events, ask=lambda p, s, i: (bad, 1))
check("an unknown game from the model is ignored", got2["game"]["name"], None)
check("a nonsense event list changes nothing", [e["kind"] for e in got2["events"]], ["combat", "combat"])

with patch.object(visionai.ai, "ready", return_value=False):
    check("no AI set up means no second look", visionai.classify("v.mp4", events), None)
check("no moments means nothing to label", visionai.classify("v.mp4", []), None)

with patch.object(visionai.ai, "ready", return_value=True), \
        patch.object(visionai.vision, "frame_jpegs", return_value=[]):
    check("an unreadable video is skipped quietly", visionai.classify("v.mp4", events, ask=ask), None)

print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
