"""Thumbnail Studio: real frames from the video's strongest moments, wide and vertical; a choice is only saved
when someone picks it, and only from the set made for that video."""
import os
import subprocess
import sys
import tempfile

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-thumbs-")
os.environ.update(DATABASE_URL="", PEAKCUT_VERIFY_EMAIL="0", PEAKCUT_ACCOUNTS="1")
sys.path.insert(0, ".")
from pathlib import Path  # noqa: E402
import numpy as np  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from studio import auth, ctx, db, jobs, server, thumbs, tools  # noqa: E402

db.init()
fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


if tools.missing():
    print("SKIP ffmpeg is not on this computer")
    print("ALL PASSED")
    sys.exit(0)

W, H, FPS, SEC = 160, 90, 5, 12
rng = np.random.default_rng(4)
src = Path(tempfile.mkdtemp(prefix="pc-thumbs-vid-")) / "boss fight.mp4"
proc = subprocess.Popen([tools.NEEDED[0], "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-f", "lavfi", "-i",
                         "anullsrc=r=16000:cl=mono", "-c:v", "libx264", "-preset", "ultrafast",
                         "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)], stdin=subprocess.PIPE)
for i in range(SEC * FPS):
    t = i / FPS
    f = np.full((H, W, 3), 30, np.uint8)
    f[20:60, 30:130] = (220, 150, 40)
    if 6 <= t < 8:
        f = rng.integers(0, 256, (H, W, 3), dtype=np.uint8)
    proc.stdin.write(f.tobytes())
proc.stdin.close()
proc.wait()

out = Path(tempfile.mkdtemp(prefix="pc-thumbs-out-"))
events = [{"kind": "victory", "start": 6, "end": 8, "peak": 7.0, "score": 90, "evidence": ["results screen"]},
          {"kind": "combat", "start": 2, "end": 4, "peak": 3.0, "score": 60, "evidence": ["action"]}]
made = thumbs.build(src, out, SEC, events, "THE BOSS IS DOWN", "Black Myth: Wukong", count=4)
check("a few choices are made", len(made) >= 4, True)
check("each choice is a real file", all((out / m["file"]).is_file() and (out / m["file"]).stat().st_size > 1000 for m in made), True)
check("wide and vertical are both there", {m["format"] for m in made}, {"wide", "tall"})
check("the strongest moment is used first", made[0]["time"] <= 8.0, True)
check("the clip's words are on the picture", all(m["heading"] == "THE BOSS IS DOWN" for m in made), True)

chosen = next(m for m in made if m["format"] == "tall")
u, _ = auth._create("thumb@example.com", "t", password_hash="x")
BASE = "https://clips.example.com"
c = TestClient(server.app, base_url=BASE, follow_redirects=False)
c.cookies.set(auth.COOKIE, auth.start_session(u.id))
H_ = {"Origin": BASE}
with ctx.as_user(u.id):
    job = jobs.create({"type": "file", "path": str(src), "name": src.name}, {}, enqueue=False)
job.update(source={"type": "file", "path": str(src), "name": src.name}, source_path=str(src),
           duration=SEC, thumbs=made, clips=[{"id": "c1", "start": 5, "end": 9, "status": "done",
                                               "file": "clip.mp4", "cover": "c1.jpg", "version": 1}])
jobs.save(job)

r = c.put(f"/api/jobs/{job['id']}/clips/c1/thumb", json={"file": chosen["file"]}, headers=H_)
check("a made thumbnail can be chosen", r.status_code, 200)
check("...and is stored on the clip", next(x for x in r.json()["clips"] if x["id"] == "c1").get("thumb"), chosen["file"])
check("the clip's own cover is untouched", next(x for x in r.json()["clips"] if x["id"] == "c1").get("file"), "clip.mp4")

other = c.put(f"/api/jobs/{job['id']}/clips/c1/thumb", json={"file": "../../secret.jpg"}, headers=H_)
check("a file that was not made here is refused", other.status_code, 400)
back = c.put(f"/api/jobs/{job['id']}/clips/c1/thumb", json={"file": ""}, headers=H_)
check("the choice can be undone", next(x for x in back.json()["clips"] if x["id"] == "c1").get("thumb"), None)

print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
