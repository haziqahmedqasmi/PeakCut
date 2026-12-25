"""Post queue: decides when each finished clip goes to which account, posts it, and tracks views."""
import re
import secrets
import threading
import time
from pathlib import Path

import json

from . import accounts, alerts, config, creators, ctx, jobs, live, zernio

_lock = threading.RLock()
_FILE = config.DATA_DIR / "posts.json"
try:
    _posts: list = json.loads(_FILE.read_text(encoding="utf-8")) if _FILE.exists() else []
except ValueError:
    _posts = []


def _mine() -> list:
    u = ctx.uid()
    return [p for p in _posts if p.get("user") == u]
OPEN = ("scheduled", "posting")


def _save():
    with _lock:
        tmp = _FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(_posts, indent=1), encoding="utf-8")
        tmp.replace(_FILE)


def forget(uid: str):
    """Drop everything queued or recorded for a deleted account, so nothing is posted or retried for it any more."""
    with _lock:
        for p in _posts:
            if p.get("user") == uid:
                p["status"] = "deleted"          # the posting loop may be holding this one already: it then skips it
        _posts[:] = [p for p in _posts if p.get("user") != uid]
        _save()


def _day(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))


def _mirror(p):
    """Copy the post's state onto its clip so the clip card can show it."""
    job = jobs.get(p["job"])
    clip = next((c for c in job["clips"] if c["id"] == p["clip"]), None) if job else None
    if clip is not None:
        clip.setdefault("posts", {})[p["id"]] = {k: p.get(k) for k in ("account", "account_name", "platform", "status", "url", "due_at", "error", "processing", "via", "draft")}
        jobs.save(job)


def _next_slot(account_id, gap_min, cap):
    """Earliest time that respects the gap between posts and the daily cap for this account."""
    mine = [p for p in _mine() if p["account"] == account_id and p["status"] in OPEN + ("posted",)]
    # no gap: as soon as it's made, whatever else is queued; with a gap: that long after the account's last post
    t = time.time() if not gap_min else max(time.time(), max((p.get("posted_at") or p["due_at"] for p in mine), default=0) + gap_min * 60)
    for _ in range(30):
        if sum(1 for p in mine if _day(p.get("posted_at") or p["due_at"]) == _day(t)) < cap:
            break
        lt = time.localtime(t + 86400)
        t = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 9, 0, 0, 0, 0, -1))  # 9:00 next day
    return t


MAX_AHEAD = 366 * 86400      # a post can be planned up to a year ahead


def _when(at) -> float:
    """A time picked by hand on the schedule: a Unix time, now or later (a minute's slack for a slow click)."""
    try:
        t = float(at)
    except (TypeError, ValueError):
        raise ValueError("Pick a date and time for this post.")
    if t != t or t < time.time() - 60:
        raise ValueError("That time has already passed. Pick a time from now on.")
    if t > time.time() + MAX_AHEAD:
        raise ValueError("Posts can be planned up to a year ahead.")
    return max(t, time.time())


def enqueue(job, clip, account_ids, now=False, at=None, day=None, gap_min=None, cap=None, tiktok=None) -> list:
    c = creators.get(job["creator"]) or creators.DEFAULTS
    gap_min = c["post_gap_min"] if gap_min is None else gap_min    # a campaign's auto-post brings its own spacing
    cap = c["daily_cap"] if cap is None else cap
    at = None if now or at is None else _when(at)
    tt = accounts.tiktok_choices(tiktok)   # chosen on the posting screen: drafts, or the person's own choices. None: as always
    made = []
    with _lock:
        if day is not None and at is not None:  # added from a day on the calendar: that day's limit counts
            d0 = float(day)   # the limit is per platform: three a day means three on YouTube, three on Instagram, three on TikTok
            dcap = int(accounts.settings().get("day_limit", 3))
            want = {}
            for aid in account_ids:
                a = accounts.get(aid)
                if a:
                    want[a["platform"]] = want.get(a["platform"], 0) + 1
            for plat, n in want.items():
                used = sum(1 for p in _mine() if p["status"] in OPEN + ("posted",) and p.get("platform") == plat
                           and d0 <= (p.get("posted_at") or p["due_at"]) < d0 + 86400)
                if used + n > dcap:
                    name = accounts.ZERNIO_NAMES.get(plat, plat)
                    raise ValueError(f"{name} already has {used} of {dcap} posts on this day. Pick another day for {name}.")
        for aid in account_ids:
            acc = accounts.get(aid)
            if not acc:
                continue
            if any(p["job"] == job["id"] and p["clip"] == clip["id"] and p["account"] == aid
                   and p["status"] in OPEN + ("posted",) for p in _mine()):
                continue  # never post the same clip to the same account twice
            due = time.time() if now else at if at is not None else _next_slot(aid, gap_min, cap)
            p = {"id": secrets.token_hex(8), "user": ctx.uid(), "job": job["id"], "clip": clip["id"], "creator": job["creator"],
                 "account": aid, "account_name": acc["name"], "platform": acc["platform"], "status": "scheduled",
                 "due_at": due, "created": time.time(), "title": clip.get("title") or clip.get("hook") or "Clip",
                 "score": clip.get("score", 0), "tries": 0, "url": "", "remote_id": "", "error": None, "views": None,
                 "now": bool(now)}     # "Post now" was pressed: it goes out even while posting is paused
            if tt and acc["platform"] == "tiktok" and not accounts.is_zernio(acc):
                p.update(draft=tt["mode"] == "draft", tt=tt)
            _posts.append(p)
            made.append(p)
        _save()
    for p in made:
        _mirror(p)
    return made


def on_clip_ready(job, clip):
    """Called once when a clip first finishes rendering. A clip made for a campaign with auto-post on goes by the
    campaign's settings (from a video, an upload or a recording alike); otherwise by its streamer's auto-post."""
    e = creators.campaign(None, job.get("campaign")) if job.get("campaign") else None
    ap = (e or {}).get("autopost") or {}
    if e and e.get("ready", True) and ap.get("on") and ap.get("accounts"):
        if clip.get("score", 0) < ap["min_score"]:
            return  # includes hand-made clips (score 0): those wait for you to press Post
        mine = {a["id"] for a in accounts.list_accounts()}
        made = enqueue(job, clip, [a for a in ap["accounts"] if a in mine], gap_min=ap["gap_min"], cap=ap["cap"])
        if made and job.get("creator"):
            creators.log(job["creator"], f"{e['name']}: queued for {len(made)} account(s): {clip.get('title') or clip.get('hook')}")
        return
    c = creators.get(job["creator"])
    if not c or not c["autopost"] or not c["accounts"]:
        return
    if clip.get("score", 0) < c["post_min_score"]:
        return  # includes hand-made clips (score 0): those wait for you to press Post
    made = enqueue(job, clip, c["accounts"])
    if made:
        creators.log(c["id"], f"Queued for {len(made)} account(s): {clip.get('title') or clip.get('hook')}")


# a channel's own page on each site: not a video, a clip or one of the site's own pages
_CHANNEL = re.compile(r"(?:^|[/.])(?:(youtube)\.com/(@[\w.\-]+)|(twitch)\.tv/(?!(?:videos|directory|clip|popout|moderator)(?:[/?]|$))(\w+)(?=/?(?:$|[?#]))"
                      r"|(kick)\.com/(?!(?:video|videos|clips|categories|browse)(?:[/?]|$))([\w\-]+)(?=/?(?:$|[?#])))", re.I)


def _who(creator, uploader="") -> tuple:
    """Who made the original stream, and on which site: the name in their channel link, else the channel's own name,
    else what they are called in PeakCut."""
    for url in [creator.get("channel", "")] + list((creator.get("channels") or {}).values()):
        m = _CHANNEL.search(url or "")
        if m:
            site, name = next((s, n) for s, n in zip(m.groups()[::2], m.groups()[1::2]) if n)
            return name, "" if site.lower() == "youtube" else f" on {site.capitalize()}"
    return uploader or creator.get("name", ""), ""


def credit_line(creator, uploader="") -> str:
    """The line naming the streamer that a post will carry: empty when turned off, or when the line the person added
    themselves already names them (as a whole word: "Kai" is not named by "Kaiser")."""
    who, site = _who(creator, uploader) if creator.get("post_credit") else ("", "")
    if not who or re.search(rf"(?<![\w.\-]){re.escape(who.lstrip('@'))}(?![\w\-])", creator.get("post_footer") or "", re.I):
        return ""
    return f"🎥 Credit: {who}{site}"


def _caption(clip, creator, uploader=""):
    # A description the person wrote themselves is posted as it is, without the AI's hashtags added to it, and
    # one that already ends with its hashtags does not get them twice.
    tags = "" if clip.get("fixed_description") or clip.get("hashtags_in_description") else " ".join("#" + h for h in clip.get("hashtags", []))
    return "\n\n".join(x for x in (clip.get("description", ""), credit_line(creator, uploader), tags, creator.get("post_footer", "")) if x)


_yt_pause = [0.0]          # YouTube posts wait until this time (the app's daily allowance from Google is used up)


def _pacific_midnight() -> float:
    """The next midnight in California, when Google's daily API allowance resets."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo("America/Los_Angeles"))
    return (now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).timestamp()


def _post(p):
    if p.get("platform") == "youtube" and time.time() < _yt_pause[0] and not accounts.is_zernio(accounts.get(p["account"])):
        p.update(due_at=_yt_pause[0] + 60)
        _save()
        return
    job = jobs.get(p["job"])
    clip = next((c for c in job["clips"] if c["id"] == p["clip"]), None) if job else None
    acc = accounts.get(p["account"])
    try:
        if clip and clip.get("status") in ("queued", "rendering"):
            # the clip is being made again with new changes: post the new version once it's ready
            p.update(status="scheduled", due_at=time.time() + 30)
            _save()
            return
        if not clip or clip.get("status") != "done":
            raise RuntimeError("The clip no longer exists or is not finished.")
        if not acc:
            raise RuntimeError("That account was disconnected.")
        path = Path(job["dir"]) / "clips" / clip["file"]
        creator = creators.get(job["creator"]) or dict(creators.DEFAULTS, name="clips")
        title, cap = clip.get("title") or clip.get("hook") or "Clip", _caption(clip, creator, job.get("uploader", ""))
        if accounts.is_zernio(acc):
            # Zernio posts it: the post stays "posting" until Zernio says it is up (or why not), see _check_zernio
            rid = zernio.post(acc, path, title, cap + ("\n\n#Shorts" if acc["platform"] == "youtube" else ""), creator["privacy"],
                              clip.get("hashtags", []), f"{p['id']}-{p.get('round', 0)}", p.setdefault("zn", {}), _save)
            p.update(status="posting", processing=True, via="zernio", uploaded_at=time.time(), remote_id=rid, url="", error=None)
            _save()
            _mirror(p)
            return
        if acc["platform"] == "youtube":
            # the language the captions are in (Hinglish counts as Hindi), and when it was streamed or recorded
            lang = ((job.get("options") or {}).get("cap_lang") or (clip.get("heard") or {}).get("lang") or job.get("lang") or "")[:2]
            lang = {"ro": "hi"}.get(lang, lang)
            rid, url = accounts.youtube_upload(acc, path, title, cap + "\n\n#Shorts", clip.get("hashtags", []), creator["privacy"],
                                               lang=lang, recorded=float(job.get("created") or 0))
        elif acc["platform"] == "instagram":
            rid, url = accounts.instagram_upload(acc, path, f"{title}\n\n{cap}", job["id"])
        elif acc["platform"] == "tiktok":
            if (p.get("tt") or {}).get("mode") == "direct":    # chosen on the posting screen: posted just so
                rid, url = accounts.tiktok_direct(acc, path, p["tt"])
            elif p.get("draft"):                                # to the person's TikTok drafts: they post it there
                rid, url = accounts.tiktok_draft(acc, path)
            else:                                               # an automatic post: as public as TikTok allows
                rid, url = accounts.tiktok_upload(acc, path, f"{title}\n\n{cap}", creator["privacy"])
        elif acc["platform"] == "twitter":
            rid, url = accounts.x_upload(acc, path, f"{title}\n\n{cap}")
        elif acc["platform"] == "linkedin":
            rid, url = accounts.linkedin_upload(acc, path, f"{title}\n\n{cap}", title)
        elif acc["platform"] == "threads":
            rid, url = accounts.threads_upload(acc, path, f"{title}\n\n{cap}", job["id"])
        else:
            raise RuntimeError("That kind of account is no longer supported.")
        if acc["platform"] == "youtube":
            # the file is there, but YouTube still processes it (its link shows "processing" until then): the post
            # stays "posting" and becomes "posted" once YouTube says it's ready to watch (_processing below)
            p.update(status="posting", processing=True, uploaded_at=time.time(), remote_id=rid, url=url, error=None)
        else:
            p.update(status="posted", posted_at=time.time(), remote_id=rid, url=url, error=None)
            creators.log(p["creator"], f"{'Sent to the TikTok drafts of' if p.get('draft') else 'Posted to'} {acc['name']}: {title}")
    except Exception as e:  # noqa: BLE001
        ours = not accounts.is_zernio(acc)      # the waits below are about PeakCut's own apps: a Zernio error never sets them off
        if ours and "spam_risk_too_many_pending_share" in str(e) and p.get("waited", 0) < 8:
            # TikTok holds at most five unposted drafts a day for one account: this one waits its turn
            p["waited"] = p.get("waited", 0) + 1
            p.update(status="scheduled", due_at=time.time() + 6 * 3600,
                     error="TikTok already has 5 drafts waiting on this account. Post or delete them in TikTok; this one is tried again later.")
            _save()
            _mirror(p)
            return
        if ours and ("quotaExceeded" in str(e) or "dailyLimitExceeded" in str(e)):
            # the app's own daily allowance from Google (every channel together) is used up: every YouTube post waits
            # until it resets (midnight Pacific time), then goes out in order. Nothing fails.
            _yt_pause[0] = _pacific_midnight()
            p.update(status="scheduled", due_at=_yt_pause[0] + 60,
                     error="YouTube's daily upload allowance is used up. It will post after it resets.")
            _save()
            _mirror(p)
            return
        if ours and ("uploadLimitExceeded" in str(e) or "exceeded the number of videos" in str(e)) and p.get("waited", 0) < 3:
            # YouTube's own limit on how many videos this channel may upload in a day: trying again in 10 minutes
            # only fails again, so this clip waits for tomorrow (up to three days), and the card says why.
            p["waited"] = p.get("waited", 0) + 1
            lt = time.localtime(time.time() + 86400)
            p.update(status="scheduled", due_at=time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 9, 0, 0, 0, 0, -1)),
                     error="YouTube's daily upload limit for this channel was reached. It will post tomorrow.")
            _save()
            _mirror(p)
            return
        p["tries"] += 1
        p["error"] = str(e)[-300:]
        if p["tries"] < 3 and clip and acc:
            p.update(status="scheduled", due_at=time.time() + 600)  # try again in 10 minutes
        else:
            p["status"] = "failed"
            creators.log(p["creator"], f"Post failed on {p['account_name']}: {p['error']}")
            alerts.notify(f"post failed on {p['account_name']} ({p['title']}): {p['error'][:200]}", kind="post")
    _save()
    _mirror(p)


def _go(p):
    try:
        with ctx.as_user(p["user"]):
            _post(p)
    except Exception:  # noqa: BLE001
        pass


def _run():
    # Posts go out on time: the queue is looked at every 3 seconds, and each due post uploads on its own thread,
    # so nine posts planned for 6 pm all start at 6 pm instead of waiting behind each other's uploads.
    while True:
        time.sleep(3)
        due = [p for p in list(_posts) if p["status"] == "scheduled" and p["due_at"] <= time.time() and p.get("user")]
        for p in due:
            try:
                with ctx.as_user(p["user"]):
                    if accounts.settings()["paused"] and not p.get("now"):
                        continue        # paused stops the queue; a clip you pressed "Post now" on still goes
                    with _lock:
                        if p["status"] != "scheduled":
                            continue
                        p["status"] = "posting"
                threading.Thread(target=_go, args=(p,), daemon=True).start()
            except Exception:  # noqa: BLE001
                pass


PROCESSING_MAX = 3 * 3600      # YouTube is still busy after this long: counted as posted (the video is there)
REASONS = {"duplicate": "YouTube found it's the same as a video already on the channel.",
           "length": "YouTube says the video is too long.", "copyright": "YouTube rejected it for copyright.",
           "uploadAborted": "The upload stopped before it finished.", "tooSmall": "YouTube says the file is too small.",
           "codec": "YouTube couldn't read the video."}


def _processing():
    """Every 20 seconds: YouTube uploads still being processed by YouTube become posted once it's done, or failed
    (with YouTube's reason) if it turned them down."""
    while True:
        time.sleep(20)
        check_processing()


GONE_CHECK, _gone_at = 6 * 3600, [0.0]


def check_gone(days=14):
    """Every few hours: YouTube posts from the last two weeks that YouTube no longer has (deleted on the channel, or
    taken down) stop showing as posted, and say what happened."""
    recent = [p for p in list(_posts) if p.get("platform") == "youtube" and p["status"] == "posted" and p.get("remote_id")
              and p.get("user") and p.get("via") != "zernio" and time.time() - float(p.get("posted_at") or 0) < days * 86400]
    changed = False
    for uid in {p["user"] for p in recent}:
        try:
            with ctx.as_user(uid):
                for aid in {p["account"] for p in recent if p["user"] == uid}:
                    acc = accounts.get(aid)
                    ps = [p for p in recent if p["user"] == uid and p["account"] == aid]
                    if not acc:
                        continue
                    states = accounts.youtube_states(acc, [p["remote_id"] for p in ps])
                    for p in ps:
                        state, why = states.get(p["remote_id"], ("processed", ""))
                        if state in ("deleted", "rejected"):
                            p.update(status="failed", removed=True, error=REASONS.get(why) or "This video is no longer on YouTube: it was deleted on the channel or taken down by YouTube.")
                            _mirror(p)
                            changed = True
        except Exception:  # noqa: BLE001 - looked at again next time
            pass
    if changed:
        _save()


def _check_zernio(waiting):
    """Posts handed to Zernio become posted (with their link) or failed (with Zernio's reason). Asked every 20 seconds
    for the first ten minutes, then every five: TikTok can take hours, and every person's posts share this loop."""
    changed = False
    for p in waiting:
        now = time.time()
        if now < p.get("next_check", 0):
            continue
        try:
            with ctx.as_user(p["user"]):
                what, info = zernio.check(p)
                if what == "posted":
                    p.update(status="posted", processing=False, posted_at=time.time(), url=info, error=None)
                    creators.log(p["creator"], f"Posted to {p['account_name']} through Zernio: {p.get('title', '')}")
                elif what == "failed":
                    p.update(status="failed", processing=False, error=info)
                    creators.log(p["creator"], f"Post failed on {p['account_name']}: {info}")
                    alerts.notify(f"post failed on {p['account_name']} ({p.get('title', '')}): {info}", kind="post")
                else:
                    if now - p.get("uploaded_at", now) > 600:
                        p["next_check"] = now + 300
                    continue
                p.pop("next_check", None)
                _mirror(p)
                changed = True
        except Exception:  # noqa: BLE001 - asked again in 20 seconds
            pass
    if changed:
        _save()


LINK_WAIT = 3 * 86400


def _zernio_links():
    """A network can call a post published before it has a link for it (TikTok does): those keep being asked about
    until the link is there, every minute at first and every half hour after that, for three days."""
    changed, now = False, time.time()
    for p in list(_posts):
        since = now - float(p.get("posted_at") or 0)
        if p.get("via") == "zernio" and p.get("url") and p.get("user") and zernio._link(p["platform"], p["url"]) not in ("", p["url"]):
            p["url"] = zernio._link(p["platform"], p["url"])        # posted before YouTube links pointed at the Short
            with ctx.as_user(p["user"]):
                _mirror(p)
            changed = True
        if p.get("via") != "zernio" or p["status"] != "posted" or p.get("url") or not p.get("remote_id") or not p.get("user") \
                or since > LINK_WAIT or now < p.get("next_check", 0):
            continue
        p["next_check"] = now + (60 if since < 900 else 1800)
        try:
            with ctx.as_user(p["user"]):
                what, info = zernio.check(p)
                if what == "posted" and info:
                    p["url"] = info
                    p.pop("next_check", None)
                    _mirror(p)
                    changed = True
        except Exception:  # noqa: BLE001 - asked again later
            pass
    if changed:
        _save()


def check_processing():
    _zernio_links()
    if time.time() - _gone_at[0] > GONE_CHECK:
        _gone_at[0] = time.time()
        try:
            check_gone()
        except Exception:  # noqa: BLE001
            pass
    """YouTube uploads still being processed: posted once YouTube is done, failed if it turned them down."""
    waiting = [p for p in list(_posts) if p["status"] == "posting" and p.get("processing") and p.get("user")]
    _check_zernio([p for p in waiting if p.get("via") == "zernio"])
    waiting = [p for p in waiting if p.get("via") != "zernio"]
    for uid in {p["user"] for p in waiting}:
        try:
            with ctx.as_user(uid):
                mine = [p for p in waiting if p["user"] == uid]
                for aid in {p["account"] for p in mine}:
                    acc = accounts.get(aid)
                    ps = [p for p in mine if p["account"] == aid]
                    if not acc:
                        for p in ps:
                            p.update(status="failed", processing=False, error="That account was disconnected.")
                            _mirror(p)
                        continue
                    states = accounts.youtube_states(acc, [p["remote_id"] for p in ps])
                    for p in ps:
                        state, why = states.get(p["remote_id"], ("uploaded", ""))
                        late = time.time() - p.get("uploaded_at", time.time()) > PROCESSING_MAX
                        if state == "processed" or (state == "uploaded" and late):
                            p.update(status="posted", processing=False, posted_at=time.time(), error=None)
                            creators.log(p["creator"], f"Posted to {p['account_name']}: {p.get('title', '')}")
                        elif state in ("failed", "rejected", "deleted"):
                            msg = REASONS.get(why) or ("The video was deleted on YouTube." if state == "deleted" else f"YouTube couldn't finish the video ({why or state}).")
                            p.update(status="failed", processing=False, error=msg)
                            creators.log(p["creator"], f"Post failed on {p['account_name']}: {msg}")
                            alerts.notify(f"post failed on {p['account_name']} ({p.get('title', '')}): {msg}", kind="post")
                        else:
                            continue
                        _mirror(p)
        except Exception:  # noqa: BLE001 - asked again in 20 seconds
            pass
    if waiting:
        _save()


STATS_DAYS = 14             # how long a post's numbers are followed; after that the last ones are kept
_stats_error = {}           # user id -> why Zernio gave no numbers the last time, shown on the Results page


def _stats_for(recent):
    """New numbers for these posts of the signed-in user. Each network is asked on its own: one that is down doesn't
    stop the others."""
    own = [p for p in recent if p.get("via") != "zernio"]
    for aid in {p["account"] for p in own if p["platform"] == "youtube"}:
        acc = accounts.get(aid)
        try:
            counts = accounts.youtube_counts(acc, [p["remote_id"] for p in own if p["account"] == aid]) if acc else {}
        except Exception:  # noqa: BLE001 - asked again in half an hour
            continue
        with _lock:
            for p in own:
                if p["account"] == aid and p["remote_id"] in counts:
                    p.update(counts[p["remote_id"]])
    for p in own:
        acc = accounts.get(p["account"]) if p["platform"] == "instagram" else None
        try:
            v = accounts.instagram_views(acc, p["remote_id"]) if acc else None
        except Exception:  # noqa: BLE001
            continue
        if v is not None:
            with _lock:
                p["views"] = v
    _zernio_stats([p for p in recent if p.get("via") == "zernio" and p.get("remote_id")],
                  # TikTok gives an own app no numbers: Zernio has them when the same TikTok account is connected there
                  [p for p in own if p["platform"] == "tiktok" and str(p.get("remote_id") or "").isdigit()])


BARS = ("views", "likes", "comments")        # what the bars of the Results page can show


def _note_day(posts):
    """Keep each post's numbers as they stand today, so the Results page can show how many came in on each day."""
    today = _day(time.time())
    with _lock:
        for p in posts:
            now = {k: p[k] for k in BARS if p.get(k) is not None}
            if now:
                p.setdefault("by_day", {})[today] = now


def _daily(posts, since) -> dict:
    """The bars of the Results page, oldest day first, each network on its own, with its views, likes and
    comments. "posted": today's numbers of what went out that day. "gained": what came in on that day, known only from
    "counted_from", when PeakCut began to keep it. What a post from before that already had is on no day. A number
    nobody has given is left out, never 0. The columns go back 90 days at most ("cut" says that they stop there)."""
    posted, gained = {}, {}
    first = min((day for p in posts for day in list(p.get("by_day") or {})), default=None)

    def add(to, day, p, k, n):
        row = to.setdefault(day, {}).setdefault(p["platform"], {})
        row[k] = row.get(k, 0) + n
    for p in posts:
        out, last = _day(p["posted_at"]), {}
        if p["posted_at"] >= since:
            for k in BARS:
                if p.get(k) is not None:
                    add(posted, out, p, k, p[k])
        for day, seen in sorted((p.get("by_day") or {}).items()):
            for k, n in seen.items():
                if k in last or out >= first:
                    add(gained, day, p, k, max(0, n - last.get(k, 0)))
            last.update(seen)
    now = time.time()
    oldest = max(since, min([p["posted_at"] for p in posts] or [now]))
    start = max(oldest, now - 89 * 86400)
    days, t = [], time.mktime(time.strptime(_day(start), "%Y-%m-%d")) + 43200        # noon: safe when the clocks change
    while _day(t) <= _day(now):
        days.append({"day": _day(t), "posted": posted.get(_day(t), {}), "gained": gained.get(_day(t), {})})
        t += 86400
    return {"days": days, "counted_from": first, "cut": _day(start) > _day(oldest)}


def _zernio_stats(sent, tiktoks):
    _stats_error.pop(ctx.uid(), None)
    if not zernio.key():
        return
    try:
        for ps, by in ((sent, "postId"), (tiktoks, "platformPostId")):
            counts = zernio.counts([p["remote_id"] for p in ps], by) if ps else {}
            for p in ps:
                n = dict(counts.get(str(p["remote_id"])) or {})
                link = n.pop("link", "")
                new = link and not p.get("url")
                with _lock:
                    p.update(n, **({"url": link} if new else {}))
                if new:
                    _mirror(p)
    except zernio.ZernioError as e:
        _stats_error[ctx.uid()] = str(e)


def _stats():
    while True:
        for uid in {p.get("user") for p in _posts if p.get("user")}:
            try:
                with ctx.as_user(uid):
                    recent = [p for p in _mine() if p["status"] == "posted" and time.time() - p["posted_at"] < STATS_DAYS * 86400]
                    _stats_for(recent)
                    _note_day(recent)
            except Exception:  # noqa: BLE001
                pass
        _save()
        time.sleep(1800)


def results(days=30) -> dict:
    """How the signed-in user's posted clips are doing: one row per clip, newest first, with its post on each network.
    days: posts of the last so many days, 0 for all. A number nobody has given yet is None, never 0."""
    try:
        days = int(days)
    except (TypeError, ValueError):
        raise ValueError("Pick how many days to show.")
    # whole days, today included, so the list and the bars above it show the same posts
    since = time.mktime(time.strptime(_day(time.time() - (days - 1) * 86400), "%Y-%m-%d")) if days > 0 else 0
    names = {c["id"]: c["name"] for c in creators.all_creators()}
    rows = {}
    out = [p for p in _mine() if p["status"] == "posted" and not p.get("draft") and p.get("posted_at")]
    for p in out:
        if p["posted_at"] < since:
            continue
        r = _row(p, names)
        c = rows.setdefault((p["job"], p["clip"]), {"job": p["job"], "clip": p["clip"], "title": p.get("title") or "", "creator": p.get("creator"),
                                                    "creator_name": r["creator_name"], "cover": r["cover"], "clip_ok": r["clip_ok"], "at": r["at"], "posts": []})
        c["at"] = min(c["at"], r["at"])
        c["posts"].append({"platform": p["platform"], "account_name": p.get("account_name") or "", "url": p.get("url") or "", "at": r["at"], "day": _day(r["at"]),
                           "via": p.get("via") or "", **{k: p.get(k) for k in zernio.COUNTS}})
    return {"clips": sorted(rows.values(), key=lambda c: -c["at"]), "daily": _daily(out, since), "zernio": bool(zernio.key()), "note": _stats_error.get(ctx.uid(), "")}


def cancel(pid):
    with _lock:
        p = next((p for p in _mine() if p["id"] == pid), None)
        if not p or p["status"] != "scheduled":
            raise ValueError("Only posts that are still waiting can be cancelled.")
        p["status"] = "cancelled"
        _save()
    _mirror(p)


def retry(pid):
    with _lock:
        p = next((p for p in _mine() if p["id"] == pid), None)
        if not p or p["status"] not in ("failed", "cancelled"):
            raise ValueError("Only failed or cancelled posts can be retried.")
        # a new round: Zernio then takes it as a new post, not a resend of the one that failed
        p.update(status="scheduled", due_at=time.time(), tries=0, error=None, round=p.get("round", 0) + 1)
        p.pop("next_check", None)
        _save()
    _mirror(p)


def move(pid, at):
    """Give a waiting post a new time, picked on the schedule. The gap and daily cap do not apply: the time was chosen."""
    t = _when(at)
    with _lock:
        p = next((p for p in _mine() if p["id"] == pid), None)
        if not p or p["status"] != "scheduled":
            raise ValueError("Only posts that are still waiting can be moved.")
        p.update(due_at=t, waited=0)
        _save()
    _mirror(p)
    return _row(p, {})


def post_now(pid):
    """Send a waiting post straight away, even while posting is paused (the same as pressing Post now on a clip)."""
    with _lock:
        p = next((p for p in _mine() if p["id"] == pid), None)
        if not p or p["status"] != "scheduled":
            raise ValueError("Only posts that are still waiting can be posted now.")
        p.update(due_at=time.time(), now=True)
        _save()
    _mirror(p)


def waiting() -> int:
    """How many of the signed-in user's posts are still to go out: the count beside Schedule in the sidebar."""
    return sum(1 for p in _mine() if p["status"] in OPEN)


def posted() -> int:
    """How many of the signed-in user's posts have gone out: the sidebar turns its dot green when this grows."""
    return sum(1 for p in _mine() if p["status"] == "posted")


def _row(p, names) -> dict:
    """One post as the schedule shows it: never the owner's id, plus the clip's cover picture when it still exists."""
    r = {k: v for k, v in dict(p).items() if k not in ("user", "remote_id", "tries", "waited", "zn", "by_day")}
    r["creator_name"] = names.get(p.get("creator"), "")
    r["at"] = p.get("posted_at") if p["status"] == "posted" and p.get("posted_at") else p["due_at"]
    job = jobs.get(p["job"])
    clip = next((c for c in job["clips"] if c["id"] == p["clip"]), None) if job else None
    r["cover"] = f"/media/{job['id']}/{clip['cover']}?v={clip.get('version', 0)}" if clip and clip.get("cover") else ""
    r["clip_ok"] = bool(clip and clip.get("status") == "done")
    return r


def schedule(start, end) -> dict:
    """Every post of the signed-in user whose time falls in [start, end): waiting ones by when they go out, posted
    ones by when they went out. Cancelled ones are included so the page can show them when asked."""
    try:
        start, end = float(start), float(end)
    except (TypeError, ValueError):
        raise ValueError("Pick the days to show.")
    if not (start == start and end == end) or end <= start or end - start > 62 * 86400:
        raise ValueError("Show at most two months at a time.")
    names = {c["id"]: c["name"] for c in creators.all_creators()}
    rows = []
    for p in _mine():
        t = p.get("posted_at") if p["status"] == "posted" and p.get("posted_at") else p["due_at"]
        if start <= t < end:
            rows.append(_row(p, names))
    rows.sort(key=lambda r: r["at"])
    return {"posts": rows, "paused": accounts.settings()["paused"],
            "accounts": [{"id": a["id"], "platform": a["platform"], "name": a["name"]} for a in accounts.list_accounts()],
            "waiting": waiting(), "day_limit": int(accounts.settings().get("day_limit", 3))}


def overview() -> dict:
    today = _day(time.time())
    _posts = _mine()  # everything below is about the signed-in user only
    rows = []
    all_cs, all_js = creators.all_creators(), jobs.list_jobs()
    for c in all_cs:
        js = [j for j in all_js if j["creator"] == c["id"]]
        clips = [k for j in js for k in j["clips"] if k.get("status") == "done"]
        ps = [p for p in _posts if p["creator"] == c["id"]]
        views = sum(p["views"] or 0 for p in ps)
        rows.append({
            "id": c["id"], "name": c["name"],
            "state": "recording" if live.active_for(c["id"]) else "waiting" if c["auto_watch"] and c["channel"] else "idle",
            "autopost": c["autopost"] and bool(c["accounts"]),
            "clips_today": sum(1 for k in clips if _day(k.get("made_at", 0)) == today), "clips_total": len(clips),
            "posted_today": sum(1 for p in ps if p["status"] == "posted" and _day(p["posted_at"]) == today),
            "posted_total": sum(1 for p in ps if p["status"] == "posted"),
            "queued": sum(1 for p in ps if p["status"] in OPEN), "failed": sum(1 for p in ps if p["status"] == "failed"),
            "views": views, "earnings": round(views / 1000 * c["rate_per_1k"], 2)})
    names = {c["id"]: c["name"] for c in all_cs}
    queue = sorted((p for p in _posts if p["status"] in OPEN), key=lambda p: p["due_at"])
    done = sorted((p for p in _posts if p["status"] in ("posted", "failed")), key=lambda p: -(p.get("posted_at") or p["due_at"]))[:15]
    show = [{**{k: v for k, v in dict(p).items() if k not in ("user", "by_day")}, "creator_name": names.get(p["creator"], "")} for p in queue + done]
    # last 14 days, oldest first, for the home graph
    days = [_day(time.time() - 86400 * i) for i in range(13, -1, -1)]
    made, posted, views = {d: 0 for d in days}, {d: 0 for d in days}, {d: 0 for d in days}
    for j in all_js:
        for k in j["clips"]:
            d = _day(k.get("made_at") or j["created"])
            if k.get("status") == "done" and d in made:
                made[d] += 1
    for p in _posts:
        if p["status"] == "posted" and _day(p["posted_at"]) in posted:
            posted[_day(p["posted_at"])] += 1
            views[_day(p["posted_at"])] += p["views"] or 0
    daily = [{"day": d, "clips": made[d], "posted": posted[d], "views": views[d]} for d in days]
    return {"paused": accounts.settings()["paused"], "creators": rows, "posts": show, "daily": daily,
            "alerts": alerts.configured(), "recording": len(live.active_mine())}


def digest_text() -> str:
    o = overview()
    lines = ["PeakCut daily summary"]
    for r in o["creators"]:
        lines.append(f"- {r['name']}: {r['state']}, {r['clips_today']} clips today, {r['posted_today']} posted today, "
                     f"{r['queued']} waiting, {r['failed']} failed, {r['views']} views")
    if not o["creators"]:
        lines.append("No creators set up yet.")
    if o["paused"]:
        lines.append("Posting is paused.")
    return "\n".join(lines)


def start():
    with _lock:
        for p in _posts:
            if p["status"] == "posting" and not p.get("processing"):  # interrupted mid-upload last time
                p.update(status="failed", error="The studio closed during this upload. Check the account, then retry.")
        _save()
    jobs.on_clip_ready.append(on_clip_ready)
    threading.Thread(target=_run, daemon=True).start()
    threading.Thread(target=_stats, daemon=True).start()
    threading.Thread(target=_processing, daemon=True).start()
    threading.Thread(target=alerts.digest_loop, args=(digest_text,), daemon=True).start()
    threading.Thread(target=alerts.keep_awake_loop,
                     args=(lambda: bool(live.active()) or any(p["status"] in OPEN for p in _posts),), daemon=True).start()
