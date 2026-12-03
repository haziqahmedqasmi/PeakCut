"""Mark a moment, an empty webcam, several AI keys, the watermark and the trim filmstrip. No network."""
import json, os, subprocess, sys, tempfile
from pathlib import Path
DATA = tempfile.mkdtemp(prefix="pc-feat-")
os.environ.update(PEAKCUT_DATA=DATA, DATABASE_URL="")
sys.path.insert(0, ".")
from types import SimpleNamespace
from studio import ctx, ai, creators, facecam, live, render, vault  # noqa: E402
fails = []
ctx.set_uid("u_local")
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)

# ---- mark a moment
d = tempfile.mkdtemp(dir=DATA)
s = live.Session({"title": "t", "uploader": "u", "dir": d, "creator": "", "ai": {}, "source": {"url": "", "name": "t"}}, {"sleep": 0, "buffer_min": 10})
try: s.mark(); err = False
except ValueError: err = True
check("nothing recorded yet: no mark", err)
s.samples = 100 * live.SR
at = s.mark()
check("a mark clips from before it to after it", (at, s.manual[-1]["start"], s.manual[-1]["end"], s.manual[-1]["why"]), (100.0, 75.0, 110.0, "Marked by you"))

# ---- webcam
check("no file: the camera stays", facecam.occupied(Path(DATA) / "none.mp4", [0, 0, 100, 100]))
check("no box: the camera stays", facecam.occupied(Path(DATA) / "none.mp4", None))
blank = Path(DATA) / "blank.mp4"
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=640x360:d=4", "-pix_fmt", "yuv420p", str(blank)], check=True)
check("a clip with nobody in the camera box hides it", facecam.occupied(blank, [10, 10, 200, 150]), False)

check("only the stretch asked for is looked at", facecam.occupied(blank, [10, 10, 200, 150], start=1.0, length=2.0), False)

# ---- several AI keys
K1, K2, K3 = "key-one-aaaaaaaaaaaa", "key-two-bbbbbbbbbbbb", "key-three-cccccccccc"
ai.save("groq", ["llama-3.3-70b-versatile"], "", K1, [K2, K3, K2, "", K1])
check("up to three keys, no repeats", ai.all_keys(), [K1, K2, K3])
raw = (Path(DATA) / "ai.json").read_text()
check("none of them is written as plain text", any(k in raw for k in (K1, K2, K3)), False)
check("the first key is used first", ai.key(), K1)
resp = SimpleNamespace(status_code=429, text=f"limit for {K1}", headers={})
try: ai._fail(resp, "m")
except ai.AIError as e: msg = str(e)
check("a limit moves on to the next key", ai.key(), K2)
check("keys are taken out of error text", K1 not in msg and "<key>" in msg)
ai.rotate(); ai.rotate()
check("...and round again", ai.key(), K1)
check("the page sees only the endings", ai.public()["extra_hints"], ["bbbb", "cccc"])
ai.save("groq", ["llama-3.3-70b-versatile"], "", None)
check("saving without them keeps the extra keys", ai.all_keys(), [K1, K2, K3])
ai.save("groq", ["llama-3.3-70b-versatile"], "", None, [])
check("an empty list removes them", ai.all_keys(), [K1])

# ---- watermark
check("no watermark at first", creators.clip_extras(None, "").get("logo"), None)
pic = Path(DATA) / "wm.png"
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=1", "-frames:v", "1", str(pic)], check=True)
wd = creators._wm_dir(); wd.mkdir(parents=True, exist_ok=True)
(wd / "watermark.png").write_bytes(pic.read_bytes())
creators.set_watermark("watermark.png", "tr", "m", 40)
lg = creators.clip_extras(None, "").get("logo") or {}
check("every clip gets it", (Path(lg.get("path", "")).name, lg.get("pos"), lg.get("size"), lg.get("opacity")), ("watermark.png", "tr", "m", 40))
creators.set_watermark(None, "nowhere", "huge", 5)
w = creators.watermark()
check("bad settings are ignored", (w["pos"], w["size"], w["opacity"]), ("tr", "m", 40))
args, flt, at_ = render._logo(lg, 2)
check("a see-through watermark is faded in the filter", "colorchannelmixer=aa=0.40" in flt)
creators.set_watermark("")
check("removing it leaves none", creators.watermark(), {})

print("ALL PASSED" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
