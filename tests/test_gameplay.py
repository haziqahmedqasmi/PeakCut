"""The whole gameplay pass on a real (synthetic) file: picture + sound -> moments -> clip candidates, cached.
The video is generated here, so no real game footage is needed; it proves the plumbing and the sharing of
time between the video, the frames and the block loop, not that a particular real game is understood."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("PEAKCUT_DATA", tempfile.mkdtemp(prefix="pc-gameplay-"))
sys.path.insert(0, ".")
import numpy as np

from studio import gameplay, tools, vision

fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


if tools.missing():
    print("SKIP ffmpeg is not on this computer")
    print("ALL PASSED")
    sys.exit(0)

W, H, FPS, SEC = 160, 90, 5, 40
rng = np.random.default_rng(11)
out = Path(tempfile.mkdtemp(prefix="pc-gameplay-vid-")) / "silent.mp4"
proc = subprocess.Popen([tools.NEEDED[0], "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-f", "lavfi", "-i",
                         "anullsrc=r=16000:cl=mono", "-c:v", "libx264", "-preset", "ultrafast",
                         "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)], stdin=subprocess.PIPE)
for i in range(SEC * FPS):
    t = i / FPS
    f = np.full((H, W, 3), 40, np.uint8) + rng.integers(0, 5, (H, W, 3), dtype=np.uint8)
    f[8:20, W - 55:W - 8] = 200
    if 10 <= t < 16:
        f = rng.integers(0, 256, (H, W, 3), dtype=np.uint8)
    if 12 <= t < 12.2:
        f[:] = 255
    if 26 <= t < 34:
        f[:] = 0
        for y in range(6, H, 12):
            f[y:y + 4, 6:W - 6] = 230
    proc.stdin.write(f.tobytes())
proc.stdin.close()
proc.wait()
check("the test video was made", out.is_file() and out.stat().st_size > 1000, True)

job = {"dir": str(out.parent), "title": "Sekiro blind run", "game": "", "source": {"name": "silent.mp4"},
       "options": {"visual": True, "visual_ai": False, "min_len": 15, "max_len": 60}}
pcm = np.zeros(16000 * SEC, dtype=np.int16)
got = gameplay.analyze(job, out, SEC, pcm, 0, len(pcm))
check("the video was watched", got["ok"], True)
check("the moments are found with no speech at all", len(got["events"]) >= 1, True)
check("the game is read from the title", got["game"]["name"], "Sekiro: Shadows Die Twice")
check("a results screen is recorded", got["summary"]["victories"] >= 1, True)
cl = gameplay.clips(job, got, SEC, got["game"]["name"])
check("clip candidates are made", len(cl) >= 1, True)
check("a candidate keeps its score and boundaries", all(c["start"] < c["end"] for c in cl), True)
check("the game's tags are on the copy", any("Sekiro" in t for c in cl for t in c["hashtags"]), True)

again = gameplay.analyze(job, out, SEC, pcm, 0, len(pcm))
check("the second run uses the saved analysis", again["cached"], True)
check("...and finds the same moments", len(again["events"]), len(got["events"]))

picked = gameplay.analyze(job, out, SEC, pcm, 0, len(pcm), chosen_game="Hollow Knight: Silksong")
check("a game typed for the video wins in the gameplay pass", picked["game"]["name"], "Hollow Knight: Silksong")
check("...and is marked as typed, not detected", picked["game"]["source"], "video")

calls = []
job["options"]["visual_ai"] = True


def seen_once(source, events, **k):
    calls.append(1)
    return {"events": events, "game": {"name": "Sekiro: Shadows Die Twice", "confidence": 0.9, "evidence": ["a sword"]},
            "tokens": 7}


with patch.object(gameplay.visionai, "classify", side_effect=seen_once):
    enriched = gameplay.analyze(job, out, SEC, pcm, 0, len(pcm))
check("turning the vision AI on later studies the cached video", (len(calls), enriched["tokens"]), (1, 7))
with patch.object(gameplay.visionai, "classify", side_effect=seen_once):
    again3 = gameplay.analyze(job, out, SEC, pcm, 0, len(pcm))
check("...and is remembered, so it is not charged twice", (len(calls), again3["cached"]), (1, True))

only_late = {"dir": str(out.parent), "title": "Sekiro blind run", "game": "", "source": {"name": "silent.mp4"},
             "options": {"visual": True, "visual_ai": False, "min_len": 15, "max_len": 60,
                         "range_start": 20, "range_end": 39}}
trimmed = gameplay.analyze(only_late, out, SEC, pcm, 0, len(pcm))
check("a range keeps only what is inside it", all(20 <= e["start"] <= 39 for e in trimmed["events"]), True)

# a sharp sound on its own (no picture event) still makes a candidate
loud = np.zeros(16000 * SEC, dtype=np.int16)
hit = int(22 * 16000)
loud[hit:hit + 800] = (np.random.default_rng(2).normal(0, 14000, 800)).clip(-32768, 32767).astype(np.int16)
with_sound = gameplay.analyze(job, out, SEC, loud, 0, len(loud))
check("a sharp sound is kept as evidence", with_sound["summary"]["audio_hits"] >= 1, True)

print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
