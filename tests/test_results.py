"""Results: the numbers of posted clips from every network. A stand-in for Zernio runs on this machine and YouTube is
replaced, so nothing is sent anywhere. Checks: Zernio's numbers reach the right posts; a number nobody gave stays
unknown instead of 0; TikToks posted with an own app get their numbers too; one network failing doesn't stop the
others; clips are grouped; other people's posts never show."""
import json, os, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

asked, state = [], {"code": 200}
ROWS = [
    {"postId": "z1", "platform": "tiktok", "platformPostId": "111", "platformPostUrl": "https://www.tiktok.com/@a/video/111",
     "metrics": {"views": 1500, "likes": 40, "comments": 0, "shares": 3}},
    {"postId": "z2", "platform": "instagram", "platformPostId": "222", "platformPostUrl": "https://www.instagram.com/reel/x/",
     "metrics": {"views": None, "likes": None, "comments": None, "shares": None}},             # not read by Zernio yet
    {"postId": "outside", "platform": "tiktok", "platformPostId": "333", "platformPostUrl": "https://www.tiktok.com/@a/video/333",
     "metrics": {"views": 7, "likes": 0, "comments": 0, "shares": None}}]


class Zernio(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        asked.append((u.path, q))
        by = "postId" if "postId" in q else "platformPostId"
        ids = q.get(by, "").split(",")
        rows, at = [r for r in ROWS if r[by] in ids], int(q.get("cursor") or 0)          # one row a page, to see that all are read
        body = {"data": rows[at:at + 1], "pagination": {"nextCursor": str(at + 1) if at + 1 < len(rows) else None}} if state["code"] == 200 else {"error": {"message": "Analytics add-on required"}}
        raw = json.dumps(body).encode()
        self.send_response(state["code"])
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


srv = ThreadingHTTPServer(("127.0.0.1", 0), Zernio)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ.update(PEAKCUT_DATA=tempfile.mkdtemp(prefix="pc-results-"), DATABASE_URL="", PEAKCUT_ZERNIO="1", ZERNIO_API_KEY="",
                  ZERNIO_API_URL=f"http://127.0.0.1:{srv.server_port}/v2")
sys.path.insert(0, ".")
from studio import accounts, auth, ctx, db, posting, zernio   # noqa: E402
db.init()
fails = []


def check(n, ok, x=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  {x}" if x and not ok else "")); ok or fails.append(n)


def user(mail):
    u = auth.signup(mail, "secret-password-1", "A person")
    return (u[0] if isinstance(u, tuple) else u).id


now = time.time()
me, other = user("results@example.com"), user("other@example.com")


def post(i, clip, platform, rid, via="", uid=None, ago=3600, **kw):
    return {"id": i, "user": uid or me, "job": "j1", "clip": clip, "creator": "c1", "account": "acc_" + platform, "account_name": "@a", "platform": platform,
            "status": "posted", "due_at": now - ago, "posted_at": now - ago, "created": now - ago, "title": "Clip " + clip, "score": 80,
            "tries": 0, "url": "", "remote_id": rid, "error": None, "views": None, "via": via, **kw}


yt, tt, ig = post("p1", "clip1", "youtube", "yt1"), post("p2", "clip1", "tiktok", "z1", "zernio"), post("p3", "clip1", "instagram", "z2", "zernio")
own_tt, old = post("p4", "clip2", "tiktok", "333", ago=7200), post("p5", "clip3", "youtube", "yt3", ago=40 * 86400, views=12)
draft, theirs = post("p6", "clip4", "tiktok", "v_inbox~1", draft=True), post("p7", "clip9", "youtube", "yt9", uid=other)
posting._posts[:] = [yt, tt, ig, own_tt, old, draft, theirs]
accounts.get = lambda aid: {"id": aid, "platform": aid[4:]}
accounts.youtube_counts = lambda acc, ids: {"yt1": {"views": 100, "likes": 5, "comments": 1}}
mine = [yt, tt, ig, own_tt]

with ctx.as_user(me):
    posting._stats_for(mine)
    shown = []
    posting._mirror = lambda p: shown.append(p["remote_id"])
    check("without a Zernio key, Zernio is never asked", not asked, str(asked))
    check("...and YouTube's own numbers still arrive", (yt["views"], yt["likes"], yt["comments"]) == (100, 5, 1), str(yt))

    accounts._write("zernio.json", {"key": "zk_test_results_key"})
    posting._stats_for(mine)
    check("a post made through Zernio gets its numbers", (tt["views"], tt["likes"], tt["shares"]) == (1500, 40, 3), str(tt))
    check("...a real 0 is kept as 0", tt["comments"] == 0)
    check("...and the clip's card gets the link too", "z1" in shown, str(shown))
    check("Zernio's answer is read to its last page", any(q.get("cursor") == "1" and q["limit"] == "100" for _, q in asked), str(asked))
    check("...and its link, when it had none", tt["url"] == "https://www.tiktok.com/@a/video/111", tt["url"])
    check("a post Zernio hasn't read yet stays unknown", ig["views"] is None and "likes" not in ig, str(ig))
    check("a TikTok posted with an own app gets its numbers from Zernio", own_tt["views"] == 7, str(own_tt))
    check("only its own posts are asked about", {i for _, q in asked for i in (q.get("postId") or q["platformPostId"]).split(",")} == {"z1", "z2", "333"}, str(asked))

    r = posting.results(30)
    check("one row per clip, newest first", [c["clip"] for c in r["clips"]] == ["clip1", "clip2"], str(r))
    check("...with each network beside the other", [p["platform"] for p in r["clips"][0]["posts"]] == ["youtube", "tiktok", "instagram"])
    check("...an unknown number is None", r["clips"][0]["posts"][2]["views"] is None and r["clips"][0]["posts"][2]["likes"] is None)
    check("...nobody else's posts, no drafts, no ids of the owner", "clip9" not in str(r) and "clip4" not in str(r) and me not in str(r))
    check("all time shows the older ones too", [c["clip"] for c in posting.results(0)["clips"]] == ["clip1", "clip2", "clip3"])
    check("Home counts the views of Zernio posts too", sum(d["views"] for d in posting.overview()["daily"]) == 1607, str(posting.overview()["daily"][-1]))

    # the bars: by the day a clip went out, and by the day the views came in
    d = posting.results(7)["daily"]
    today, yesterday = posting._day(now), posting._day(now - 86400)
    check("seven days are seven bars, today last", len(d["days"]) == 7 and d["days"][-1]["day"] == today, str(d))
    check("nothing counted by day yet", d["counted_from"] is None and not any(x["gained"] for x in d["days"]))
    fresh = post("p8", "clip5", "youtube", "yt8", ago=1, views=30, likes=3, comments=1)
    seen = post("p9", "clip6", "youtube", "yt9", ago=5 * 86400, views=900, likes=20, comments=2, by_day={yesterday: {"views": 800, "likes": 15}})
    before = post("p10", "clip7", "tiktok", "444", ago=5 * 86400, views=70)
    posting._posts[:] = [fresh, seen, before]
    posting._note_day(posting._posts)
    posting._note_day(posting._posts)
    d = posting.results(7)["daily"]
    check("today's bar: all views of a clip posted today, only the new ones of an older clip", d["days"][-1]["gained"].get("youtube", {}).get("views") == 130, str(d))
    check("...likes the same way, and comments only once there is a reading to compare with", d["days"][-1]["gained"]["youtube"] == {"views": 130, "likes": 8, "comments": 1}, str(d))
    check("...what an older post had before the first reading is on no day", "tiktok" not in d["days"][-1]["gained"] and d["counted_from"] == yesterday, str(d))
    check("by posting day, the numbers stand on the day the clip went out", d["days"][-6]["posted"] == {"youtube": {"views": 900, "likes": 20, "comments": 2}, "tiktok": {"views": 70}} and d["days"][-1]["posted"]["youtube"]["views"] == 30, str(d))
    late = post("p11", "clip8", "tiktok", "555", ago=86400, views=500, by_day={today: {"views": 500}})
    posting._posts[:] = [seen, late]
    d = posting.results(7)["daily"]
    check("a first reading that comes after midnight stands on the day it came", d["days"][-1]["gained"]["tiktok"] == {"views": 500}, str(d))
    posting._posts[:] = [post("p12", "clip9b", "instagram", "x"), post("p13", "clip10", "youtube", "y", ago=200 * 86400, views=5)]
    r = posting.results(0)
    check("a number nobody gave is left out of the columns", not any(x["posted"].get("instagram") for x in r["daily"]["days"]), str(r["daily"]["days"][-1]))
    check("all time: at most 90 columns, and the page is told", len(r["daily"]["days"]) == 90 and r["daily"]["cut"] and not posting.results(7)["daily"]["cut"])
    check("each post says its day, as the columns count it", r["clips"][0]["posts"][0]["day"] == today)
    check("the kept readings are not sent to the page", "by_day" not in str(posting.results(7)) and "by_day" not in str(posting.overview()))
    posting._posts[:] = [yt, tt, ig, own_tt, old, draft, theirs]

    state["code"] = 402
    yt["views"] = 0
    posting._stats_for(mine)
    check("Zernio saying no is explained on the page", "Analytics add-on required" in posting.results(30)["note"], posting.results(30)["note"])
    check("...the numbers from before stay", tt["views"] == 1500 and yt["views"] == 100)
    state["code"] = 200

    def down(acc, ids):
        raise RuntimeError("YouTube is down")
    accounts.youtube_counts = down
    tt["views"] = 1
    posting._stats_for(mine)
    check("YouTube being down doesn't stop the others", tt["views"] == 1500 and posting.results(30)["note"] == "", str(tt))
    asked.clear()
    zernio.counts([f"id{i}" for i in range(150)])
    check("at most 100 posts are asked about at a time", [len(q["postId"].split(",")) for _, q in asked] == [100, 50])
with ctx.as_user(other):
    check("someone else sees only their own", [c["clip"] for c in posting.results(0)["clips"]] == ["clip9"])

srv.shutdown()
print("\nALL PASS" if not fails else f"\nFAILED: {fails}")
sys.exit(1 if fails else 0)
