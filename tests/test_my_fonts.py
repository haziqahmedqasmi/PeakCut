"""Fonts people bring: a .ttf or .otf file put in the my-fonts folder can be picked in Styles, is drawn in clips from
its own file, and a font taken out again falls back to the default. Broken files, copies of a bundled font and odd
file names are left out. Only the owner is told where the folder is, and only listed fonts are ever sent.
Runs against the code directly, with its own empty data folder."""
import os, re, shutil, subprocess, sys, tempfile
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-myfonts-"); os.environ["DATABASE_URL"] = ""
os.environ["PEAKCUT_FETCH_MODEL"] = "0"; os.environ["PEAKCUT_ACCOUNTS"] = "0"     # no sign-in: whoever opens the page is the owner
sys.path.insert(0, ".")
from pathlib import Path  # noqa: E402
from studio import auth, config, ctx, db, myfonts, render, templates  # noqa: E402
db.init()
fails = []


def check(n, ok, x=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  {x}" if x and not ok else "")); ok or fails.append(n)


mine = config.MY_FONTS_DIR
render.install_fonts()
check("the my-fonts folder is made by itself", mine.is_dir())
check("...with a short how-to in it", "ttf" in (mine / "README.txt").read_text(encoding="utf-8"))
check("an empty folder: no fonts of your own", myfonts.fonts() == {})

# A font of someone's own: a bundled one under another name (the name inside the file is changed, same length).
d = Path("studio/fonts/Anton-Regular.ttf").read_bytes()
(mine / "Antom Sans.ttf").write_bytes(d.replace("Anton".encode("utf-16-be"), "Antom".encode("utf-16-be")).replace(b"Anton", b"Antom"))
(mine / "broken.ttf").write_bytes(b"this is not a font")
shutil.copyfile("studio/fonts/Bangers-Regular.ttf", mine / "Bangers copy.ttf")
shutil.copyfile(mine / "Antom Sans.ttf", mine / "it's odd.ttf")
(mine / "notes.txt").write_text("hello", encoding="utf-8")

got = myfonts.fonts()
check("a font put in the folder is listed, by the name inside it", got.get("my:Antom Sans.ttf", {}).get("name") == "Antom Regular", str(got))
check("...a broken file, a copy of a bundled font, an odd file name and other files are not", set(got) == {"my:Antom Sans.ttf"}, str(set(got)))

# ---- picking it in a style
KEY = "my:Antom Sans.ttf"
look = templates.clean_look({"cap": {"font": KEY}, "hook": {"font": KEY}})
check("a style can use it for captions and the heading", (look["cap"]["font"], look["hook"]["font"]) == (KEY, KEY))
check("...not a font that is not in the folder", templates.clean_look({"cap": {"font": "my:nope.ttf"}})["cap"]["font"] == templates._CAP["font"])
check("...nor a path out of the folder", templates.clean_look({"cap": {"font": "my:../../secret.ttf"}})["cap"]["font"] == templates._CAP["font"])
u, _ = auth._create("mf@example.com", "M", password_hash="x")
with ctx.as_user(u.id):
    a = templates.all_templates()
check("the Styles page gets it, with its sizes for the preview", a["my_fonts"] == {KEY: "Antom Regular"} and KEY in a["em"] and KEY in a["hk"])
check("...measured from its own file", render._Font.get(KEY).path.endswith("Antom Sans.ttf"))

words = [{"w": w, "s": i * 0.4, "e": i * 0.4 + 0.3} for i, w in enumerate("this is my own font".split())]
ass = render.build_ass(words, 0, 2, "Big text here", look["cap"], [], 300, 1380, hook_look=look["hook"])
check("the caption file asks for it by the name inside it", re.search(r"^Style: Cap,([^,]+),", ass, re.M)[1] == "Antom Regular")
check("...and so does the heading", "\\fnAntom Regular\\" in ass)

if shutil.which("ffmpeg"):
    work = Path(tempfile.mkdtemp(prefix="pkm"))
    render.copy_fonts(work / "f", look)
    check("it is copied in under a short name of its own", (work / "f" / "own0.ttf").is_file() and not (work / "f" / "Antom Sans.ttf").exists())
    (work / "t.ass").write_text(ass, encoding="utf-8")
    log = subprocess.run(["ffmpeg", "-hide_banner", "-v", "debug", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:d=1",
                          "-vf", "ass=t.ass:fontsdir=f", "-frames:v", "1", "-f", "null", "-"],
                         cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    picked = dict(re.findall(r"fontselect: \((.+?), \d+, \d+\) -> ([^,]+),", log))
    check("ffmpeg draws it from its own file, not a stand-in", picked.get("Antom Regular", "").startswith("Antom"), str(picked))
    shutil.rmtree(work, ignore_errors=True)

    vid = Path(os.environ["PEAKCUT_DATA"]) / "v.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:d=3:r=30", "-f", "lavfi", "-i", "sine=d=3",
                    "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(vid)], check=True)
    out = Path(os.environ["PEAKCUT_DATA"]) / "out"
    render.render_clip(vid, out, "m1", {"start": 0, "end": 2, "hook": "hi", "look": look}, words, 1280, 720)
    check("a real clip is made in it", (out / "m1.mp4").stat().st_size > 10000)
else:
    print("SKIP ffmpeg is not installed here, so the font was not drawn")

# ---- taken out of the folder again
(mine / "Antom Sans.ttf").unlink()
check("a font taken out is no longer listed", KEY not in myfonts.fonts())
look2 = templates.clean_look({"cap": {"font": KEY}, "hook": {"font": KEY}})
check("...a style that used it goes back to the default font", (look2["cap"]["font"], look2["hook"]["font"]) == (templates._CAP["font"], templates._HOOK["font"]))
check("...and a clip still asks for a font that is there", re.search(r"^Style: Cap,([^,]+),", render.build_ass(words, 0, 2, "", {"font": KEY}, [], 300, 1380), re.M)[1] == "Poppins ExtraBold")

# ---- the routes: the folder is told to the owner only, and only listed fonts are sent
from fastapi.testclient import TestClient  # noqa: E402
from studio import server  # noqa: E402
shutil.copyfile(mine / "it's odd.ttf", mine / "Antom Sans.ttf")
with TestClient(server.app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000)) as c:
    r = c.get("/api/fonts/file", params={"k": KEY})
    check("a listed font is sent", r.status_code == 200 and r.content[:4] == b"\x00\x01\x00\x00", str(r.status_code))
    for bad in ("my:../../peakcut.db", "my:it's odd.ttf", "my:notes.txt", "../.env", "Anton"):
        check(f"...anything else is not: {bad}", c.get("/api/fonts/file", params={"k": bad}).status_code == 404)
    r = c.get("/api/fonts/folder")
    check("the owner is told where the folder is, and can open it here", r.status_code == 200 and r.json()["folder"] == str(mine.resolve()) and r.json()["open"] is True, r.text)
away = TestClient(server.app, base_url="http://127.0.0.1:8765", client=("203.0.113.9", 5000))
r = away.get("/api/fonts/folder")
check("...from another computer, it can't be opened from the page", r.status_code == 200 and r.json()["open"] is False, r.text)
check("...and asking to open it is refused", away.post("/api/fonts/open").status_code == 400)

print(f"\n{'ALL PASS' if not fails else f'{len(fails)} FAILED'}")
sys.exit(1 if fails else 0)
