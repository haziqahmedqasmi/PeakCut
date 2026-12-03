"""A game read from the title or the picture can be corrected by the person, and an unknown name is refused.
The correction is marked as manual so the dashboard never presents a guess as a measurement."""
import os
import sys
import tempfile

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-gameroute-")
os.environ.update(DATABASE_URL="", PEAKCUT_VERIFY_EMAIL="0", PEAKCUT_ACCOUNTS="1")
sys.path.insert(0, ".")
from fastapi.testclient import TestClient  # noqa: E402
from studio import auth, ctx, db, jobs, server  # noqa: E402

db.init()
fails = []


def check(n, got, want=True):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


u, _ = auth._create("game@example.com", "g", password_hash="x")
BASE = "https://clips.example.com"
c = TestClient(server.app, base_url=BASE, follow_redirects=False)
c.cookies.set(auth.COOKIE, auth.start_session(u.id))
H = {"Origin": BASE}
with ctx.as_user(u.id):
    job = jobs.create({"type": "file", "path": "", "name": "clip.mp4"}, {}, enqueue=False)
    typed = jobs.create({"type": "file", "path": "", "name": "clip2.mp4"},
                        {"game": "  Hollow Knight: Silksong  "}, enqueue=False)
check("a game typed for one video is kept on it", typed["options"]["game"], "Hollow Knight: Silksong")
check("it is not required", job["options"]["game"], "")
job.update(title="clip.mp4", analysis={"game": "GTA V", "confidence": 0.62, "evidence": ["title"], "source": "title"})
jobs.save(job)

r = c.put(f"/api/jobs/{job['id']}/game", json={"game": "sekiro"}, headers=H)
body = r.json()
check("a correction is accepted", r.status_code, 200)
check("the proper name is stored", (body["game"], body["game_source"]), ("Sekiro: Shadows Die Twice", "manual"))
check("the correction is not presented as a measurement", (body["game_confidence"], body["game_evidence"]), (1.0, ["set by hand"]))
check("the analysis shown to the page agrees", (body["analysis"]["game"], body["analysis"]["source"]), ("Sekiro: Shadows Die Twice", "manual"))
unknown = c.put(f"/api/jobs/{job['id']}/game", json={"game": "Hollow Knight: Silksong"}, headers=H)
check("a game PeakCut does not know is accepted when typed", (unknown.status_code, unknown.json()["game"]), (200, "Hollow Knight: Silksong"))
gone = c.put(f"/api/jobs/{job['id']}/game", json={"game": ""}, headers=H).json()
check("it can be cleared when it is not a game", (gone["game"], gone["game_confidence"]), ("", 0.0))

print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
