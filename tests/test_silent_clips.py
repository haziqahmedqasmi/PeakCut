"""A video with no speech at all still becomes clips, through the real job pipeline: the picture is watched,
the moments are merged, and the clip is marked as visual so the "nobody talks" rule does not drop it.
The video is generated here. The slow, unrelated parts (speech model, rendering) are stand-ins."""
import os
import subprocess
import sys
import tempfile

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-silent-")
os.environ.update(DATABASE_URL="", PEAKCUT_VERIFY_EMAIL="0", PEAKCUT_KEEP_SOURCE="0", PEAKCUT_TIDY="0",
                  PEAKCUT_AI_PROVIDER="ollama", PEAKCUT_AI_MODELS="test-model",
                  PEAKCUT_AI_BASE_URL="http://127.0.0.1:9/v1")
sys.path.insert(0, ".")
from pathlib import Path  # noqa: E402
import numpy as np  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from studio import auth, brain, ctx, db, jobs, server, tools, transcribe  # noqa: E402

db.init()
fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


if tools.missing():
    print("SKIP ffmpeg is not on this computer")
    print("ALL PASSED")
    sys.exit(0)

W, H, FPS, SEC = 160, 90, 5, 40
rng = np.random.default_rng(21)
video = Path(tempfile.mkdtemp(prefix="pc-silent-vid-")) / "Sekiro silent.mp4"
proc = subprocess.Popen([tools.NEEDED[0], "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-f", "lavfi", "-i",
                         "anullsrc=r=16000:cl=mono", "-c:v", "libx264", "-preset", "ultrafast",
                         "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(video)], stdin=subprocess.PIPE)
for i in range(SEC * FPS):
    t = i / FPS
    f = np.full((H, W, 3), 40, np.uint8) + rng.integers(0, 5, (H, W, 3), dtype=np.uint8)
    f[8:20, W - 55:W - 8] = 200
    if 10 <= t < 16:
        f = rng.integers(0, 256, (H, W, 3), dtype=np.uint8)      # a burst of action, no words
    if 12 <= t < 12.2:
        f[:] = 255                                                # a flash
    if 26 <= t < 30:
        f[:] = 0
        for y in range(6, H, 12):
            f[y:y + 4, 6:W - 6] = 230                             # a still results screen
    if 31 <= t < 34:
        f = rng.integers(0, 256, (H, W, 3), dtype=np.uint8)      # a second burst, after the results
    proc.stdin.write(f.tobytes())
proc.stdin.close()
proc.wait()
check("the silent test video was made", video.is_file(), True)

# ---- a person and a job, as the dashboard makes it
u, _ = auth._create("silent@example.com", "s", password_hash="x")
BASE = "https://clips.example.com"
cl = TestClient(server.app, base_url=BASE, follow_redirects=False)
cl.cookies.set(auth.COOKIE, auth.start_session(u.id))
with ctx.as_user(u.id):
    job = jobs.create({"type": "file", "path": str(video), "name": video.name},
                      {"visual": True, "visual_ai": False, "max_clips": 5}, enqueue=False)
job.update(source={"type": "file", "path": str(video), "name": video.name}, source_path=str(video), title=video.name)
jobs.save(job)

asked = []
transcribe.transcribe = lambda *a, **k: []                       # nobody talks
transcribe.model_ready = lambda: True                            # and no 480 MB download for this test
brain.find_clips = lambda *a, **k: asked.append(1) or ([], {})   # must not be needed
jobs.render_one = lambda j, c, w: c.update(status="done", file="x.mp4", cover="x.jpg", version=1)
jobs.slim = lambda *a, **k: 0

with ctx.as_user(u.id):
    jobs._run_job(job)

check("the silent video is done", job["status"], "done")
check("it made at least one clip", len(job["clips"]) >= 1, True)
check("the clip came from the picture, not the words", all(c.get("visual") for c in job["clips"]), True)
check("no captions were asked of a clip with no speech", all(c.get("captions") is False for c in job["clips"]), True)
check("the speech picker was never called", asked, [])
check("the analysis is recorded for the dashboard", (job.get("analysis") or {}).get("summary", {}).get("moments", 0) >= 1, True)
check("the game is read from the file name", (job.get("analysis") or {}).get("game"), "Sekiro: Shadows Die Twice")
check("the clip says why it was picked", all(c.get("reason") for c in job["clips"]), True)
check("the clip has a title, description and tags of its own",
      all(c.get("title") and c.get("description") and c.get("hashtags") for c in job["clips"]), True)

# ---- words and picture together: the moment both saw is kept once, the silent one still gets in
with ctx.as_user(u.id):
    job2 = jobs.create({"type": "file", "path": str(video), "name": video.name},
                       {"visual": True, "visual_ai": False, "max_clips": 5}, enqueue=False)
job2.update(source={"type": "file", "path": str(video), "name": video.name}, source_path=str(video), title=video.name)
jobs.save(job2)
words = [{"w": f"word{i}", "s": float(i), "e": float(i) + 0.6} for i in range(0, 39)]
transcribe.transcribe = lambda *a, **k: list(words)


def fake_find(w, db, dur, title, uploader, n, mn, mx, log, **k):
    return [{"start": 8.0, "end": 22.0, "score": 55, "hook": "HE TALKED OVER IT", "title": "A talking moment",
             "description": "", "hashtags": [], "highlight_words": [], "category": "other", "reason": "said so"}], \
        {"model": "test-model", "tokens": 5}


brain.find_clips = fake_find
asked.clear()
with ctx.as_user(u.id):
    jobs._run_job(job2)

starts = sorted((round(c["start"], 1), round(c["end"], 1), bool(c.get("visual"))) for c in job2["clips"])
check("the talking clip is kept", any(not v for (_a, _b, v) in starts), True)
check("the silent victory is added too", any(v for (_a, _b, v) in starts), True)
check("a visual moment with talking over it keeps its captions",
      all(c.get("captions") for c in job2["clips"] if c.get("visual")), True)
check("no two clips cover the same moment", all(max(0.0, min(b1, b2) - max(a1, a2)) <= 0.5
                                                for (a1, b1, _v1), (a2, b2, _v2) in zip(starts, starts[1:])), True)

print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
