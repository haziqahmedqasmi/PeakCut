"""Posting through Zernio (zernio.com), PeakCut's sponsor and the recommended way to post. Connecting each network
with your own developer apps (accounts.py) stays available beside it.

With Zernio, a person pastes one API key and posts to every account they connected on zernio.com (YouTube,
Instagram, TikTok, X, LinkedIn, Threads), without registering any developer apps of their own. Nothing here is
needed to use PeakCut: without a key, this file does nothing.

This speaks Zernio's v2 API (https://api.zernio.com/v2; v1 stops getting updates on 7 March 2027).

How a clip goes out: PeakCut asks Zernio for an upload address, sends the video file there, confirms it arrived, then creates a post
for that one account, timed a few seconds ahead. Zernio does the posting; PeakCut asks every 20 seconds how it
went (check() below) and marks the post as posted, with its link, or failed, with Zernio's reason.

The key belongs to the person who pasted it and is kept in their own folder (users/<user>/accounts/zernio.json),
readable by the app only, and never sent back to the page: the page only learns that a key is saved."""
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from . import accounts, config, ctx

PLATFORMS = ("youtube", "instagram", "tiktok", "twitter", "linkedin", "threads")
LIMITS = {"twitter": 280, "threads": 500, "linkedin": 3000, "instagram": 2200, "tiktok": 2200, "youtube": 5000}
WAIT_MAX = 50 * 3600       # Zernio still busy after this long (TikTok can take up to 48 hours): counted as failed
_FILE = "zernio.json"


class ZernioError(RuntimeError):
    pass


# ------------------------------------------------------------------ the key
def _saved() -> dict:
    d = accounts._read(_FILE, {})
    return d if isinstance(d, dict) else {}


def _env_key() -> str:
    # the .env key is the server owner's: only used when sign-in is off and everything belongs to the owner
    return "" if config.ACCOUNTS else config.zernio_env_key()


def key() -> str:
    """The signed-in person's Zernio key: the one they pasted, or else the owner's key from .env."""
    if not config.ZERNIO_ON:
        return ""
    return str(_saved().get("key") or "").strip() or _env_key()


def status() -> dict:
    """For Settings: whether a key is set, where from, and its last four characters. Never the key itself."""
    k, saved = key(), str(_saved().get("key") or "")
    return {"on": config.ZERNIO_ON, "ready": bool(k), "from_env": bool(k) and not saved,
            "hint": ("…" + k[-4:]) if len(k) >= 12 else ("saved" if k else ""), "link": config.ZERNIO_LINK,
            "synced_at": _saved().get("synced_at") or 0,
            "accounts": sum(1 for a in accounts.list_accounts() if a.get("via") == "zernio")}


def save_key(new_key: str) -> dict:
    """Check the key with Zernio, keep it, and bring in the accounts connected there."""
    if not config.ZERNIO_ON:
        raise ValueError("Zernio is turned off on this server.")
    new_key = str(new_key or "").strip()
    if not new_key:
        raise ValueError("Paste your Zernio API key.")
    if len(new_key) > 300 or not new_key.isascii() or any(c.isspace() or not c.isprintable() for c in new_key):
        raise ValueError("That doesn't look like a Zernio API key. Copy it again from the API keys page on Zernio.")
    found = _list_accounts(new_key)                  # raises a clear message if Zernio turns the key down
    accounts._write(_FILE, {"key": new_key, "synced_at": time.time()})
    _keep_accounts(found)
    return status()


def forget():
    """Remove the saved key and every account that came through Zernio. Posts still waiting for them will fail."""
    with accounts._lock:
        accounts._write(_FILE, {})
        accounts._write("accounts.json", [a for a in accounts._read("accounts.json", []) if a.get("via") != "zernio"])


_looked: dict = {}      # user -> when their Zernio accounts were last looked at (kept in memory: a look changes no file)
FRESH = 30              # seconds: look again at most this often


def fresh() -> None:
    """Keep the Zernio accounts in step with zernio.com without anyone pressing a button. Called when someone opens
    Connected apps, picks accounts to post to, or comes back to PeakCut. Looks at most every FRESH seconds per person,
    changes the account list only when something was added or removed there, and never raises: a slow or unreachable
    Zernio just means the list stays as it was."""
    if not config.ZERNIO_ON:
        return
    uid = ctx.uid()
    if time.time() - _looked.get(uid, 0) < FRESH:
        return
    _looked[uid] = time.time()
    k = key()
    if not k:
        return
    try:
        _keep_accounts(_list_accounts(k))
    except Exception:  # noqa: BLE001 - the list stays as it was; the next look tries again
        pass


def sync() -> dict:
    """Look again at which accounts are connected on zernio.com, now."""
    k = key()
    if not k:
        raise ValueError("Add your Zernio API key first.")
    _keep_accounts(_list_accounts(k))
    _looked[ctx.uid()] = time.time()
    d = _saved()
    if d.get("key"):
        accounts._write(_FILE, {**d, "synced_at": time.time()})
    return status()


# ------------------------------------------------------------------ talking to Zernio
def _why(r) -> str:
    """Zernio's error, said plainly. The key is never part of it."""
    try:
        body = r.json()
    except ValueError:
        body = {}
    msg = str((body.get("error") if isinstance(body, dict) else "") or "").strip()[:300]
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        msg = str(body["error"].get("message") or "")[:300]
    if isinstance(body, dict) and isinstance(body.get("error"), dict) and body["error"].get("code") == "duplicate_content":
        return "Zernio already has this same clip for this account from the last 24 hours. Check the account before trying again."
    if r.status_code == 401:
        return "Zernio didn't accept the API key. Check it on zernio.com and paste it again in Settings, Connected apps."
    if r.status_code in (402, 403):
        return "Zernio said no: " + (msg or "your plan doesn't allow this. Check your Zernio account.")
    if r.status_code == 429:
        return "Zernio is getting too many requests right now. It will try again in a few minutes."
    if r.status_code >= 500:
        return f"Zernio is having trouble right now ({r.status_code}). It will try again in a few minutes."
    return f"Zernio turned this down ({r.status_code}): {msg or r.text[:200]}"


def _call(method: str, path: str, k: str, **kw):
    if not k:
        raise ZernioError("Add your Zernio API key in Settings, Connected apps, to post through Zernio.")
    headers = {"Authorization": f"Bearer {k}", "Accept": "application/json", **kw.pop("headers", {})}
    try:
        r = httpx.request(method, config.ZERNIO_API + path, headers=headers, timeout=kw.pop("timeout", 30), **kw)
    except httpx.HTTPError as e:
        raise ZernioError(f"Couldn't reach Zernio ({type(e).__name__}). Check the internet connection.") from None
    if r.status_code >= 400:
        raise ZernioError(_why(r))
    try:
        return r.json()
    except ValueError:
        raise ZernioError("Zernio sent back something PeakCut couldn't read.") from None


def _list_accounts(k: str) -> list:
    """Every account connected on Zernio. All pages or an error: a half list would look like accounts were removed."""
    out, cursor = [], ""
    for _ in range(30):
        try:
            data = _call("GET", "/accounts", k, params={"limit": 100, **({"cursor": cursor} if cursor else {})})
        except ZernioError as e:
            raise ValueError(str(e)) from None
        rows = data.get("data") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ValueError("Zernio sent back something PeakCut couldn't read.")
        out += rows
        page = data.get("pagination") or {}
        cursor = str(page.get("nextCursor") or "")
        if not page.get("hasMore") or not cursor:
            return out
    raise ValueError("Zernio has more accounts than PeakCut can list.")


def _tidy(name) -> str:
    """An account name without the "undefined" or "null" a missing last name sometimes leaves in it."""
    return " ".join(w for w in str(name or "").split() if w.lower() not in ("undefined", "null", "none"))


def _keep_accounts(found: list):
    """Make the Zernio accounts in PeakCut match what is connected on zernio.com. Accounts connected directly
    (YouTube, Instagram and TikTok through this server's own apps) are never touched."""
    with accounts._lock:
        mine = accounts._read("accounts.json", [])
        old = {a.get("zid"): a for a in mine if a.get("via") == "zernio"}
        fresh = []
        for z in found:
            if not isinstance(z, dict):
                continue
            plat, zid = str(z.get("platform") or "").lower(), str(z.get("id") or "")
            if plat not in PLATFORMS or not zid or z.get("isActive") is False or z.get("isEnabled") is False or z.get("status") in ("disconnected", "parked"):
                continue
            user = _tidy(z.get("username"))
            name = _tidy(z.get("displayName")) or (user if user.startswith("@") or not user else "@" + user) or accounts.ZERNIO_NAMES[plat]
            fresh.append({"id": (old.get(zid) or {}).get("id") or "zn_" + zid[-24:], "via": "zernio", "zid": zid, "platform": plat,
                          "name": name[:80], "added": (old.get(zid) or {}).get("added") or time.time(),
                          "detail": f"{accounts.ZERNIO_NAMES[plat]} through Zernio"})
        before = [(a.get("id"), a.get("name"), a.get("platform")) for a in mine if a.get("via") == "zernio"]
        if before == [(a["id"], a["name"], a["platform"]) for a in fresh]:
            return False                     # nothing changed on zernio.com: no write, so nobody's page redraws for nothing
        accounts._write("accounts.json", [a for a in mine if a.get("via") != "zernio"] + fresh)
        return True


# ------------------------------------------------------------------ posting
def _clip_text(platform: str, title: str, caption: str) -> str:
    text = caption if platform == "youtube" else f"{title}\n\n{caption}".strip()
    n = LIMITS.get(platform, 2200)
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def build_post(acc: dict, media_url: str, title: str, caption: str, privacy: str = "public", tags=None) -> dict:
    """The body of POST /posts for one clip to one account. Kept apart so the tests can check it."""
    plat = acc["platform"]
    target = {"platform": plat, "accountId": acc["zid"]}
    if plat == "youtube":
        target["platformOptions"] = {"title": (title or "Clip")[:100], "madeForKids": False,
                                          "visibility": privacy if privacy in ("public", "unlisted", "private") else "public"}
    elif plat == "tiktok":
        level = {"public": "PUBLIC_TO_EVERYONE", "unlisted": "MUTUAL_FOLLOW_FRIENDS", "private": "SELF_ONLY"}.get(privacy, "PUBLIC_TO_EVERYONE")
        target["platformOptions"] = {"privacyLevel": level, "allowComment": True, "allowDuet": True, "allowStitch": True,
                                          "contentPreviewConfirmed": True, "expressConsentGiven": True}
    when = (datetime.now(timezone.utc) + timedelta(seconds=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    body = {"content": _clip_text(plat, title, caption), "title": (title or "Clip")[:100],
            "mediaItems": [{"type": "video", "url": media_url}], "platforms": [target], "scheduledFor": when}
    if plat == "youtube":
        body["tags"] = _yt_tags(tags or [])
    return body


def _yt_tags(tags: list) -> list:
    out, total = [], 0
    for t in tags:
        t = str(t).strip().lstrip("#")[:100]
        if t and t not in out and total + len(t) <= 500:
            out.append(t)
            total += len(t)
    return out


def upload(path: Path, k: str) -> str:
    """Send the clip's file to Zernio's storage and confirm it arrived; returns the address Zernio will post it from."""
    size = path.stat().st_size
    got = _call("POST", "/media/uploads", k, json={"filename": path.name, "contentType": "video/mp4", "size": size},
                headers={"Idempotency-Key": secrets.token_hex(16)})
    uid, put_to, url = got.get("id"), got.get("uploadUrl"), got.get("url")
    if not uid or not put_to or not url or (config.ZERNIO_API.startswith("https://") and not str(put_to).startswith("https://")):
        raise ZernioError("Zernio didn't give an address to upload the clip to.")
    try:
        with open(path, "rb") as f:
            r = httpx.put(put_to, content=f, headers={"Content-Type": "video/mp4", "Content-Length": str(size)}, timeout=600)
    except httpx.HTTPError as e:
        raise ZernioError(f"Sending the clip to Zernio stopped ({type(e).__name__}).") from None
    if r.status_code >= 400:
        raise ZernioError(f"Sending the clip to Zernio failed ({r.status_code}).")
    for left in (2, 1, 0):
        try:
            done = _call("POST", f"/media/uploads/{uid}/complete", k)
            return str(done.get("url") or url)
        except ZernioError as e:
            if not left or "(404)" not in str(e):      # 404: their storage hasn't seen the file yet
                raise
            time.sleep(2)


def post(acc: dict, path: Path, title: str, caption: str, privacy: str, tags, attempt_id: str, memo: dict = None, keep=None) -> str:
    """Upload and hand the post to Zernio. Returns Zernio's post id; check() follows it until it is up.
    The same attempt_id never makes two posts: Zernio answers a repeat with the first answer, but only if the request
    is word for word the same. So the request is kept in `memo` (saved by `keep`) before it is sent, and a retry after
    a lost answer sends that again instead of uploading and building a new one."""
    k = key()
    if not k:
        raise ZernioError("Add your Zernio API key in Settings, Connected apps, to post through Zernio.")
    memo = {} if memo is None else memo
    if memo.get("attempt") == attempt_id and memo.get("body"):
        body = memo["body"]
    else:
        body = build_post(acc, upload(path, k), title, caption, privacy, tags)
        memo.clear()
        memo.update(attempt=attempt_id, body=body)
        if keep:
            keep()
    got = _call("POST", "/posts", k, json=body, headers={"Idempotency-Key": attempt_id}, timeout=120)
    post_id = got.get("id") if isinstance(got, dict) else None
    if not post_id:
        raise ZernioError("Zernio didn't say which post it made.")
    memo.clear()
    return str(post_id)


def _link(platform, url) -> str:
    """The link to show for a published post. It becomes a link on the page, so https only. Zernio gives a YouTube
    Short its normal watch address, which opens it as a long video: we link the Shorts one (YouTube sends a video
    that isn't a Short on to its watch page by itself)."""
    url = str(url or "")
    if not url.startswith("https://"):
        return ""
    if platform == "youtube":
        m = re.match(r"https://(?:www\.|m\.)?(?:youtube\.com/watch\?v=|youtu\.be/)([\w-]{11})", url)
        if m:
            return f"https://www.youtube.com/shorts/{m.group(1)}"
    return url


def state(post_id: str) -> tuple:
    """("posted", link) or ("failed", reason) or ("waiting", "") for a post handed to Zernio."""
    zpost = _call("GET", f"/posts/{post_id}", key())
    if not isinstance(zpost, dict):
        return "waiting", ""
    plats = [x for x in zpost.get("platforms") or [] if isinstance(x, dict)]
    t = plats[0] if plats else {}
    st = str(t.get("status") or zpost.get("status") or "").lower()
    if st == "published":
        return "posted", _link(t.get("platform"), t.get("platformPostUrl"))
    if st in ("failed", "cancelled"):
        why = ""
        for e in (t.get("error"), t.get("platformError")):
            why = str((e.get("message") if isinstance(e, dict) else e) or "").strip()
            if why:
                break
        return "failed", (why or "Zernio couldn't post it.")[:300]
    return "waiting", ""


COUNTS = ("views", "likes", "comments", "shares")


def counts(ids: list, by: str = "postId") -> dict:
    """How published posts are doing: {id: {"views", "likes", "comments", "shares", "link"}}. ids are Zernio's own post
    ids, or with by="platformPostId" the ids the network gave the posts, which also finds posts made outside Zernio on
    an account connected there. Zernio reads the networks about every 90 minutes. A post it has not read yet, or does
    not know, is left out, and so is a number the network doesn't give: unknown is never shown as 0."""
    out = {}
    ids = [str(i) for i in dict.fromkeys(ids) if i]
    for i in range(0, len(ids), 100):
        ask, cursor = {by: ",".join(ids[i:i + 100]), "metrics": ",".join(COUNTS), "limit": 100}, ""
        for _ in range(10):                                        # Zernio answers in pages
            got = _call("GET", "/metrics/posts", key(), params={**ask, **({"cursor": cursor} if cursor else {})})
            got = got if isinstance(got, dict) else {}
            for r in got.get("data") or []:
                m = r.get("metrics") if isinstance(r, dict) else None
                n = {k: int(m[k]) for k in COUNTS if isinstance(m.get(k), (int, float))} if isinstance(m, dict) else {}
                if n and r.get(by):
                    out[str(r[by])] = {**n, "link": _link(r.get("platform"), r.get("platformPostUrl"))}
            cursor = str((got.get("pagination") or {}).get("nextCursor") or "")
            if not cursor:
                break
    return out


def check(p: dict) -> tuple:
    """For the posting loop: what happened to post p (a dict from posts.json) since it was handed to Zernio."""
    try:
        result = state(p["remote_id"])
    except ZernioError as e:
        if "didn't accept the API key" in str(e):
            return "failed", str(e)
        result = ("waiting", "")
    if result[0] == "waiting" and time.time() - p.get("uploaded_at", time.time()) > WAIT_MAX:
        return "failed", "Zernio didn't finish this post in two days. Check it on zernio.com."
    return result
