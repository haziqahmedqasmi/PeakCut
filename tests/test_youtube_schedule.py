"""Scheduled YouTube posts upload straight away with YouTube's publishAt time so YouTube publishes them even when
PeakCut is closed, while local queue/auto-post and Instagram/TikTok still wait in PeakCut's queue."""
import os, sys, tempfile, time
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-ytsched-"); os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="1", PEAKCUT_VERIFY_EMAIL="0")
sys.path.insert(0, ".")
from datetime import datetime, timezone   # noqa: E402
from pathlib import Path                  # noqa: E402
from studio import accounts, auth, creators, ctx, db, jobs, posting   # noqa: E402
db.init()
fails = []


def check(n, ok, x=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  {x}" if x and not ok else ""))
    ok or fails.append(n)


def refused(f, *a):
    try:
        f(*a)
    except ValueError:
        return True
    return False


u, _ = auth._create("yts@example.com", "Y", password_hash="x")
DAY = 86400

with ctx.as_user(u.id):
    c_pub = creators.create({"name": "Public Streamer", "privacy": "public"})
    c_priv = creators.create({"name": "Unlisted Streamer", "privacy": "unlisted"})
    j_pub = jobs.create({"type": "file", "path": "", "name": "v1.mp4"}, {}, enqueue=False, creator=c_pub["id"])
    j_priv = jobs.create({"type": "file", "path": "", "name": "v2.mp4"}, {}, enqueue=False, creator=c_priv["id"])
    for j in (j_pub, j_priv):
        d = Path(j["dir"]) / "clips"
        d.mkdir(parents=True, exist_ok=True)
        for cid in ("c1", "c2", "c3", "c4"):
            (d / f"{cid}.mp4").write_bytes(b"mp4")
            j["clips"].append({"id": cid, "status": "done", "file": f"{cid}.mp4", "cover": f"{cid}.jpg",
                               "title": f"Clip {cid}", "description": "Desc", "hashtags": ["gta"], "start": 0, "end": 10})
        j["status"] = "done"
        jobs.save(j)

    accounts._put({"id": "acc_yt", "platform": "youtube", "name": "FragCut", "added": time.time(),
                   "refresh_token": "r", "access_token": "tok", "expires": time.time() + 3600})
    accounts._put({"id": "acc_ig", "platform": "instagram", "name": "IG", "added": time.time()})

    # 1. accounts.youtube_upload sends private + ISO UTC publishAt only when publish_at is given
    sent_meta = []

    class FakeResp:
        def __init__(self, data, headers=None):
            self._data, self.headers = data, headers or {}
            self.status_code = 200

        def json(self):
            return self._data

    def fake_post(url, params=None, json=None, **kw):
        sent_meta.append(("post", url, json))
        return FakeResp({}, {"Location": "https://upload.example/resumable"})

    def fake_put(url, content=None, **kw):
        sent_meta.append(("put", url))
        return FakeResp({"id": "yt123"})

    orig_post, orig_put = accounts.httpx.post, accounts.httpx.put
    accounts.httpx.post, accounts.httpx.put = fake_post, fake_put
    try:
        pub_ts = time.time() + 2 * DAY
        rid, url = accounts.youtube_upload(accounts.get("acc_yt"), Path(j_pub["dir"]) / "clips" / "c1.mp4",
                                           "Title", "Desc", ["gta"], "public", publish_at=pub_ts)
        want_iso = datetime.fromtimestamp(float(pub_ts), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        meta = sent_meta[0][2]
        check("youtube_upload sets private + UTC publishAt when scheduled",
              (rid, meta["status"]["privacyStatus"], meta["status"].get("publishAt")) == ("yt123", "private", want_iso),
              str(meta))

        sent_meta.clear()
        accounts.youtube_upload(accounts.get("acc_yt"), Path(j_pub["dir"]) / "clips" / "c1.mp4",
                                "Title", "Desc", ["gta"], "public")
        meta_now = sent_meta[0][2]
        check("youtube_upload keeps normal privacy and omits publishAt for immediate posts",
              (meta_now["status"]["privacyStatus"], "publishAt" in meta_now["status"]) == ("public", False),
              str(meta_now))
    finally:
        accounts.httpx.post, accounts.httpx.put = orig_post, orig_put

    # 2. enqueue sets immediate upload_at + publish_at ONLY for manual schedule on public YouTube
    at = time.time() + 2 * DAY
    made = posting.enqueue(j_pub, j_pub["clips"][0], ["acc_yt", "acc_ig"], at=at)
    yt = next(p for p in made if p["platform"] == "youtube")
    ig = next(p for p in made if p["platform"] == "instagram")
    check("YouTube manual schedule keeps due_at=at, sets publish_at=at and upload_at<=now",
          abs(yt["due_at"] - at) < 1 and abs((yt.get("publish_at") or 0) - at) < 1
          and (yt.get("upload_at") or 1e18) <= time.time() + 2, str(yt))
    check("Instagram stays on local queue without publish_at or upload_at",
          ig.get("publish_at") is None and ig.get("upload_at") is None, str(ig))

    queued_yt = posting.enqueue(j_pub, j_pub["clips"][1], ["acc_yt"])[0]
    check("Add to queue (no manual time) does not trigger immediate publishAt upload",
          queued_yt.get("publish_at") is None and queued_yt.get("upload_at") is None, str(queued_yt))

    priv_yt = posting.enqueue(j_priv, j_priv["clips"][0], ["acc_yt"], at=at)[0]
    check("non-public creator privacy stays on local queue instead of forcing public publishAt",
          priv_yt.get("publish_at") is None and priv_yt.get("upload_at") is None, str(priv_yt))

    # 3. Uploading while paused, quota/errors preserve due_at & publish_at, and check_processing settles into scheduled
    uploads = []
    accounts.save_settings({"paused": True})

    def fake_yt_upload(acc, path, title, desc, tags, privacy, publish_at=None):
        uploads.append((title, privacy, publish_at))
        return "yt_sched_1", "https://www.youtube.com/shorts/yt_sched_1"

    orig_up, orig_states = accounts.youtube_upload, accounts.youtube_states
    accounts.youtube_upload = fake_yt_upload
    try:
        # Simulate paused + error retry keeping due_at intact
        def fail_once(*a, **k):
            raise RuntimeError('{"error": {"code": 403, "errors": [{"reason": "quotaExceeded"}]}}')
        accounts.youtube_upload = fail_once
        posting._yt_pause[0] = 0
        posting._post(yt)
        check("quota error during YouTube schedule pushes upload_at back while keeping due_at",
              yt["status"] == "scheduled" and abs(yt["due_at"] - at) < 1 and (yt.get("upload_at") or 0) > time.time(), str(yt))
        posting._yt_pause[0] = 0
        yt["upload_at"] = time.time() - 1

        # Successful upload with publish_at
        accounts.youtube_upload = fake_yt_upload
        posting._post(yt)
        check("immediate upload passes publish_at to youtube_upload and enters processing",
              yt["status"] == "posting" and yt["processing"] and yt["remote_id"] == "yt_sched_1"
              and uploads and abs(uploads[-1][2] - at) < 1, str((yt, uploads)))

        # Still before publish_at: processing finishes -> status returns to scheduled with on_youtube=True
        accounts.youtube_states = lambda acc, ids: {i: ("processed", "") for i in ids}
        posting.check_processing()
        row = posting._row(yt, {})
        clip_post = jobs.get(j_pub["id"])["clips"][0]["posts"][yt["id"]]
        check("after YouTube processes before publish time, post stays scheduled with remote_id and no posted_at",
              yt["status"] == "scheduled" and not yt["processing"] and not yt.get("posted_at")
              and row.get("on_youtube") is True and clip_post.get("on_youtube") is True
              and "remote_id" not in row, str((yt, row, clip_post)))

        # Once uploaded to YouTube, local move/cancel/post_now are refused
        check("cannot move a post already uploaded to YouTube", refused(posting.move, yt["id"], at + DAY))
        check("cannot cancel a post already uploaded to YouTube", refused(posting.cancel, yt["id"]))
        check("cannot post_now a post already uploaded to YouTube", refused(posting.post_now, yt["id"]))

        # Ready to go live once due_at arrives (no duplicate upload)
        yt["due_at"] = time.time() - 5
        posting._finish_remote_due()
        check("once scheduled publish time arrives, post transitions to posted without re-uploading",
              yt["status"] == "posted" and yt.get("posted_at") and len(uploads) == 1, str((yt, uploads)))

        # Deletion in YouTube Studio while scheduled remotely is caught by check_gone
        yt2 = posting.enqueue(j_pub, j_pub["clips"][2], ["acc_yt"], at=at)[0]
        posting._post(yt2)
        posting.check_processing()
        accounts.youtube_states = lambda acc, ids: {i: ("deleted", "") for i in ids}
        posting.check_gone()
        check("deleting scheduled video in YouTube Studio clears scheduled state as failed",
              yt2["status"] == "failed" and yt2.get("removed") is True, str(yt2))

        # Stale publish_at that expired during wait falls back to immediate upload without stale publishAt
        yt3 = posting.enqueue(j_pub, j_pub["clips"][3], ["acc_yt"], at=at)[0]
        yt3["due_at"] = time.time() - 10
        yt3["publish_at"] = time.time() - 10
        uploads.clear()
        posting._post(yt3)
        check("expired publish_at falls back to immediate upload without publishAt",
              len(uploads) == 1 and uploads[0][2] is None and yt3.get("publish_at") is None, str((uploads, yt3)))

        # _due_uploads respects upload_at and never re-queues a post that already has remote_id
        yt4 = {"id": "p_due", "user": u.id, "job": "jd", "clip": "cd", "account": "acc_yt", "status": "scheduled",
               "due_at": at, "upload_at": time.time() - 1, "publish_at": at, "remote_id": ""}
        yt5 = {"id": "p_done_yt", "user": u.id, "job": "jd", "clip": "cd2", "account": "acc_yt", "status": "scheduled",
               "due_at": at, "upload_at": time.time() - 1, "publish_at": at, "remote_id": "already123"}
        posting._posts.extend([yt4, yt5])
        due_ids = {p["id"] for p in posting._due_uploads()}
        check("_due_uploads includes unuploaded scheduled YouTube posts and skips already-uploaded remote_id posts",
              "p_due" in due_ids and "p_done_yt" not in due_ids, str(due_ids))
    finally:
        accounts.youtube_upload = orig_up
        accounts.youtube_states = orig_states

# 4. /api/posts HTTP route reports yt_scheduled accurately
from fastapi.testclient import TestClient   # noqa: E402
from studio import server                   # noqa: E402
cl = TestClient(server.app, base_url="https://clips.example.com")
cl.cookies.set(auth.COOKIE, auth.start_session(u.id))
with ctx.as_user(u.id):
    j_http = jobs.create({"type": "file", "path": "", "name": "v3.mp4"}, {}, enqueue=False, creator=c_pub["id"])
    j_http["clips"].append({"id": "ch1", "status": "done", "file": "ch1.mp4", "cover": "ch1.jpg", "title": "HTTP Clip", "start": 0, "end": 10})
    j_http["status"] = "done"
    jobs.save(j_http)
res = cl.post("/api/posts", json={"job": j_http["id"], "clip": "ch1", "accounts": ["acc_yt", "acc_ig"], "at": time.time() + 2 * DAY},
              headers={"Origin": "https://clips.example.com"})
check("/api/posts returns queued=2 and yt_scheduled=1 for YouTube+IG manual schedule",
      res.status_code == 200 and res.json()["queued"] == 2 and res.json()["yt_scheduled"] == 1, res.text)

print("\nALL PASS" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
