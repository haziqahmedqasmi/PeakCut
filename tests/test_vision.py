"""The picture pass finds bursts of action and the results screen that follows, and does not call a HUD
flicker a moment. These are synthetic frames: they prove the measurement and the boundaries, not that
PeakCut understands a particular real game (that still needs representative footage)."""
import os
import sys
import tempfile

os.environ.setdefault("PEAKCUT_DATA", tempfile.mkdtemp(prefix="pc-vision-"))
sys.path.insert(0, ".")
import numpy as np

from studio import audioevents, highlights, vision

fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


def frames(seconds=40, fps=10, w=160, h=90):
    """A quiet picture, two bursts of noise with a flash, then a still results screen."""
    rng = np.random.default_rng(3)
    out = []
    for i in range(seconds * fps):
        t = i / fps
        f = np.full((h, w, 3), 40, np.uint8) + rng.integers(0, 5, (h, w, 3), dtype=np.uint8)
        f[8:20, w - 55:w - 8] = 200                     # HUD corner
        if int(t) % 2 == 0:
            f[11:17, w - 50:w - 12] = 250               # ...with text changing every other second
        if 10 <= t < 16 or 22 <= t < 24:
            f = rng.integers(0, 256, (h, w, 3), dtype=np.uint8)
        if 12 <= t < 12.2:
            f[:] = 255                                  # a flash
        if 28 <= t < 36:
            f[:] = 0
            for y in range(6, h, 12):
                f[y:y + 4, 6:w - 6] = 230               # a detailed, still results screen
        out.append(f)
    return np.stack(out)


s = vision.signals_from_frames(frames(), 10)
check("the signals have one value per frame", len(s["motion"]), 400)
check("the HUD corner is measured apart from the middle", s["cells"]["motion"].shape, (400, 3, 3))

ev = vision.events_from_signals(s, 40)
check("the action bursts are found", len(ev) >= 2, True)
check("the first burst starts around ten seconds", any(abs(e["start"] - 10) <= 2.5 for e in ev), True)
check("the results screen is read as a victory", any(e["victory"] for e in ev), True)
check("the changing HUD corner alone is not a moment",
      all(not (e["start"] < 8 and e["end"] <= 8) for e in ev), True)
check("every event has a reason", all(e["evidence"] for e in ev), True)
check("events are in playing order", [e["start"] for e in ev], sorted(e["start"] for e in ev))

# ---- a still picture has nothing to clip
still = np.zeros((60, 90, 160, 3), np.uint8)
check("a picture that never moves gives no moments", vision.events_from_signals(vision.signals_from_frames(still, 10), 6), [])

# ---- boundaries hold the moment, inside the limits
cl = highlights.candidates(ev, 40, 15, 25, "Sekiro: Shadows Die Twice")
check("a clip is made from each moment", len(cl) >= 2, True)
check("no clip is a sliver (a lone brief event keeps the short-event floor)",
      all(c["end"] - c["start"] >= 5 - 0.01 for c in cl), True)
check("no clip is longer than the maximum", all(c["end"] - c["start"] <= 25 + 0.01 for c in cl), True)
check("a generic burst does not claim a boss", all("boss" not in c["title"].lower() for c in cl), True)
check("a silent clip asks for no captions", all(c["captions"] is False for c in cl), True)
check("the game's tags are on the clip", any("Sekiro" in c["hashtags"] for c in cl), True)

# ---- sharp sounds: a short burst of noise stands out, silence does not
rate = 16000
pcm = np.zeros(rate * 20, dtype=np.int16)
rng = np.random.default_rng(5)
for at in (3.0, 12.0):
    a = int(at * rate)
    pcm[a:a + 800] = (rng.normal(0, 12000, 800)).clip(-32768, 32767).astype(np.int16)
hits = audioevents.events(pcm)
check("the two sharp sounds are found", len(hits), lambda n: 1 <= n <= 4)
check("they are at the right times", all(min(abs(h["t"] - 3), abs(h["t"] - 12)) <= 0.6 for h in hits), True)
check("silence has no impacts", audioevents.events(np.zeros(rate * 10, dtype=np.int16)), [])
check("a nearby impact is offered to a moment", audioevents.near(3.1, hits) is not None, True)
check("a far one is not", audioevents.near(8.0, hits, within=1.0) is None, True)

# ---- a sound-backed victory outranks a weak talking moment: scoring is not speech-only
quiet = [{"start": 10, "end": 14, "kind": "victory", "score": 70, "victory": True,
          "evidence": ["results screen", "deep boom"], "audio": {"t": 12, "score": 0.6}}]
weak = [{"start": 1, "end": 4, "kind": "action", "score": 45, "evidence": ["slight movement"]}]
both = highlights.candidates(quiet + weak, 40, 15, 25)
check("the strong (sound-backed) silent moment comes first",
      both and (both[0]["kind"] if "kind" in both[0] else both[0]["visual_kind"]), "victory")
# a results screen with no sound is a menu/map transition, not an automatic victory (real-footage rule)
menu = highlights.candidates([{"start": 10, "end": 14, "kind": "victory", "score": 70,
                               "victory": True, "evidence": ["results screen"]}], 40, 15, 25)
check("a silent results screen alone is a menu, not a Short", menu, [])

print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
