"""Studio: music and pictures kept for clips, checked on a real (tiny) render. Needs ffmpeg."""
import os, subprocess, sys, tempfile, json
from pathlib import Path
DATA = tempfile.mkdtemp(prefix="pc-studio-")
os.environ.update(PEAKCUT_DATA=DATA, DATABASE_URL="", PEAKCUT_HW_ENCODE="0")
sys.path.insert(0, ".")
from studio import addons, ctx, render  # noqa: E402
ctx.set_uid("u_local")
fails = []
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)
def ff(*a): subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)

tmp = Path(DATA)
ff("-f", "lavfi", "-i", "sine=f=330:d=3", str(tmp / "m.mp3"))
ff("-f", "lavfi", "-i", "color=c=red:s=64x64:d=1", "-frames:v", "1", str(tmp / "p.png"))
for kind, src in (("music", "m.mp3"), ("pictures", "p.png")):
    name = addons.new_name(kind, Path(src).suffix)
    addons.folder(kind).mkdir(parents=True, exist_ok=True)
    (addons.folder(kind) / name).write_bytes((tmp / src).read_bytes())
    globals()[kind[0]] = name
check("kept files are listed", (len(addons.listing("music")), len(addons.listing("pictures"))), (1, 1))
check("a made-up name finds nothing", (addons.path("music", "../../x.mp3"), addons.path("music", p), addons.path("pictures", m)), (None, None, None))
check("a track that is gone is no track", addons.clean_music({"file": "m-0000000000.mp3"}), None)
check("music volume stays between 0 and 100", addons.clean_music({"file": m, "volume": 900})["volume"], 100)
pics = addons.clean_pictures([{"file": p, "start": 5, "end": 2, "pos": "nowhere", "size": 4}, {"file": "x"}])
check("a picture is tidied: end after start, a known place, a sane size", (len(pics), pics[0]["end"] > pics[0]["start"], pics[0]["pos"], pics[0]["size"]), (1, True, "tr", 10))
parts = addons.render_parts({"start": 0, "end": 4, "music": {"file": m, "volume": 30}, "pictures": [{"file": p, "start": 1, "end": 99}, {"file": p, "start": 9, "end": 10}]})
check("pictures that start after the clip are dropped, and the rest end with it", [(x["start"], x["end"]) for x in parts["pictures"]], [(1.0, 4.0)])

src = tmp / "src.mp4"
ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=6", "-f", "lavfi", "-i", "sine=f=440:d=6", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src))
words = [{"w": "hello", "s": 0.2, "e": 0.6}, {"w": "there", "s": 0.7, "e": 1.1}]
def make(name, extras):
    r = render.render_clip(src, tmp / "out", name, {"start": 0, "end": 4, "hook": "HI", "style": "bounce", "layout": "blur"}, words, 640, 360, extras=extras)
    out = tmp / "out" / r["file"]
    j = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-show_entries", "stream=codec_type", "-of", "json", str(out)], capture_output=True, text=True).stdout)
    return float(j["format"]["duration"]), sorted(s["codec_type"] for s in j["streams"])
d0, s0 = make("plain", {})
d1, s1 = make("studio", parts)
check("a plain clip is as long as asked", round(d0), 4)
check("with music and a picture it is the same length, with picture and sound", (round(d1), s1), (4, ["audio", "video"]))
print("ALL PASSED" if not fails else f"{len(fails)} failed"); sys.exit(1 if fails else 0)
