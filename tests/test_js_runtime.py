"""YouTube needs a JavaScript runtime to download at a normal speed: the ones on this computer are all switched on for
yt-dlp, and without one PeakCut says so and asks for no more than 1080p."""
import os, sys, tempfile
os.environ.update(PEAKCUT_DATA=tempfile.mkdtemp(prefix="pc-js-"), DATABASE_URL="")
sys.path.insert(0, ".")
from pathlib import Path
from studio import media
fails = []
def check(n, got, want=True):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)
have = {"node": "/x/node", "deno": None}
media.shutil.which = lambda n, path=None: have.get(n)
check("every runtime found is switched on, in a form yt-dlp accepts", media.js_runtimes(), {"node": {}})
import yt_dlp
y = yt_dlp.YoutubeDL({"quiet": True, "js_runtimes": media.js_runtimes()})
check("yt-dlp accepts it", sorted(y._js_runtimes), ["node"])
have.update(deno="/x/deno", node="/x/node", bun=None)
check("all of them when there are several", sorted(media.js_runtimes()), ["deno", "node"])
have.update(deno=None, node=None)
check("none found: nothing is passed on, and the help says how to install one", (media.js_runtimes(), "winget install" in media.JS_HELP), ({}, True))
# a runtime installed with pip sits in this Python's scripts folder, not on the PATH
scripts = {}
media.shutil.which = lambda n, path=None: (have.get(n) if path is None else scripts.get(n))
scripts["deno"] = "/venv/Scripts/deno"
check("a runtime in this Python's own scripts folder is found without the PATH", media.js_runtimes(), {"deno": {}})
scripts.clear()
asked = {}
class FakeYDL:
    def __init__(self, o): asked.update(o)
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def download(self, urls): Path(asked["outtmpl"].replace("%(ext)s", "mp4")).write_bytes(b"x")
media._ydl = lambda o: FakeYDL(o)
media._yt = lambda url, work: work({})
out = Path(tempfile.mkdtemp())
media.download_section("https://youtu.be/abc", out, "c1", 10, 90, 2160)
check("without a runtime, a 4K request for YouTube is cut to 1080p", "height<=1080" in asked["format"] and "2160" not in asked["format"])
have.update(node="/x/node"); asked.clear(); media.shutil.which = lambda n, path=None: have.get(n)
media.download_section("https://youtu.be/abc", out, "c2", 10, 90, 2160)
check("with a runtime, 4K stays 4K", "height<=2160" in asked["format"])
print("ALL PASSED" if not fails else f"{len(fails)} failed"); sys.exit(1 if fails else 0)
