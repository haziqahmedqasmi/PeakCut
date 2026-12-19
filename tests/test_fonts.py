"""Caption fonts: every font a style can pick is bundled with its licence, the caption step really draws with it
(not a stand-in from the system), and the browser gets what it needs to keep captions the same size when the font
changes. Runs against the code directly, with its own empty data folder."""
import os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-fonts-"); os.environ["DATABASE_URL"] = ""
sys.path.insert(0, ".")
from studio import render, templates
fails = []
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)

FONT_DIR = Path("studio/fonts")
APACHE = ("LuckiestGuy-Regular.ttf", "PermanentMarker-Regular.ttf")      # these two are under LICENSE-apache.txt

# ---- the files
check("every caption font is bundled", [f for f in templates.FONTS.values() if not (FONT_DIR / f).is_file()], [])
licences = " ".join(p.name.lower() for p in FONT_DIR.glob("*.txt"))
check("every caption font comes with its licence",
      [f for f in templates.FONTS.values() if f not in APACHE and f.split("-")[0].lower() not in licences], [])
check("every bundled font file is in a list", sorted(p.name for p in FONT_DIR.glob("*.ttf")), sorted(render.FONT_FILES.values()))

# ---- sizes: the page gets each font's heading scale, which it also uses to keep captions as tall when the font changes
for n in templates.FONTS:
    f, base = render._Font.get(n), render._Font.get(templates._CAP["font"])
    cap_h = lambda font, size: font.cap * size / (font.asc + font.desc)            # noqa: E731
    size = 132 * render.hook_scale(n)
    check(f"{n}: resized by its scale, its capitals stand as tall as Poppins'", abs(cap_h(f, size) - cap_h(base, 132)) < 1)

# ---- a style can pick each font, and keeps it
for n in templates.FONTS:
    look = templates.clean_look({"cap": {"font": n}, "hook": {"font": n}})
    check(f"a style can use {n}", (look["cap"]["font"], look["hook"]["font"]), (n, n))
check("...not a made-up font", templates.clean_look({"cap": {"font": "../../etc"}})["cap"]["font"], templates._CAP["font"])

# ---- the caption step really finds each font (by the name inside the file), not a stand-in from the system
if shutil.which("ffmpeg"):
    work = Path(tempfile.mkdtemp(prefix="pkf"))
    (work / "f").mkdir()
    for p in FONT_DIR.glob("*.ttf"):
        shutil.copyfile(p, work / "f" / p.name)
    names = list(templates.FONTS)
    styles = "\n".join(f"Style: S{i},{n},40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,5,0,0,0,1"
                       for i, n in enumerate(names))
    events = "\n".join(f"Dialogue: 0,0:00:00.00,0:00:01.00,S{i},,0,0,0,,Hi" for i in range(len(names)))
    (work / "t.ass").write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 320\nPlayResY: 240\n\n[V4+ Styles]\n"
                                "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
                                "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
                                f"MarginR, MarginV, Encoding\n{styles}\n\n[Events]\n"
                                f"Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n{events}\n", encoding="utf-8")
    log = subprocess.run(["ffmpeg", "-hide_banner", "-v", "debug", "-f", "lavfi", "-i", "color=c=black:s=320x240:d=0.1",
                          "-vf", "ass=t.ass:fontsdir=f", "-frames:v", "1", "-f", "null", "-"],
                         cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    picked = dict(re.findall(r"fontselect: \((.+?), \d+, \d+\) -> ([^,]+),", log))      # the name inside the file it used
    same = lambda n: picked.get(n, "").replace("-", "").lower().startswith(n.replace(" ", "").lower())   # noqa: E731
    check("ffmpeg draws every caption font from its own file", {n: picked.get(n) for n in templates.FONTS if not same(n)}, {})
    shutil.rmtree(work, ignore_errors=True)
else:
    print("SKIP ffmpeg is not installed here, so the fonts were not drawn")

print(f"\n{'ALL PASS' if not fails else f'{len(fails)} FAILED'}")
sys.exit(1 if fails else 0)
