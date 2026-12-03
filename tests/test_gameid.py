"""Naming the game from the title, the screen, and the optional vision answer — without guessing a version."""
import os
import sys
import tempfile

os.environ.setdefault("PEAKCUT_DATA", tempfile.mkdtemp(prefix="pc-gameid-"))
sys.path.insert(0, ".")

from studio import gameid

fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


check("a title names Sekiro", gameid.identify(title="Sekiro blind run")["name"], "Sekiro: Shadows Die Twice")
check("a creator setting is the surest sign", gameid.identify(creator_game="bgmi")["confidence"], 0.99)
check("BGMI is not mistaken for PUBG", gameid.identify(hud_text="BGMI CHICKEN DINNER")["name"], "BGMI")
check("a chicken dinner alone still picks a battle royale", gameid.identify(hud_text="WINNER WINNER CHICKEN DINNER")["name"],
      "BGMI")
check("a deathblow means Sekiro", gameid.identify(hud_text="SHINOBI EXECUTION  DEATHBLOW")["name"],
      "Sekiro: Shadows Die Twice")
check("mission passed in Los Santos means GTA V", gameid.identify(hud_text="MISSION PASSED  LOS SANTOS")["name"],
      "Grand Theft Auto V")
check("Vice City means GTA VI", gameid.identify(hud_text="WELCOME TO VICE CITY")["name"], "Grand Theft Auto VI")
check("a versionless GTA stays versionless without evidence", gameid.identify(seen={"game": "Grand Theft Auto",
                                                                                     "confidence": 0.8})["name"],
      "Grand Theft Auto")
check("the vision evidence can name the version", gameid.identify(
    seen={"game": "Grand Theft Auto", "confidence": 0.9, "evidence": ["the Vice City skyline"]})["name"],
      "Grand Theft Auto VI")
check("two strong signs that disagree are both said", gameid.identify(
    title="GTA 5", seen={"game": "Grand Theft Auto VI", "confidence": 0.9, "evidence": ["Leonida"]})["evidence"],
      lambda ev: any("points to" in e for e in ev))
check("no sign at all is unknown", gameid.identify(title="a chat with friends")["name"], None)
check("an unknown game from the model is not used", gameid.identify(
    seen={"game": "Some Indie Game", "confidence": 0.99})["name"], None)
chosen = gameid.identify(title="GTA 6", creator_game="Fortnite", chosen_game="sekiro")
check("a game typed for this video wins over every guess", (chosen["name"], chosen["source"]), ("Sekiro: Shadows Die Twice", "video"))
check("...and is fully sure without pretending it was detected", (chosen["confidence"], chosen["evidence"]), (1.0, ["set for this video"]))
check("a game PeakCut does not know is still accepted when typed", gameid.identify(chosen_game="Hollow Knight: Silksong")["name"],
      "Hollow Knight: Silksong")
check("short names are the same game", gameid.same("GTA V", "Grand Theft Auto V"), True)
check("different versions are not the same game", gameid.same("GTA V", "GTA VI"), False)
check("the names offered to a person include the new games",
      {"BGMI", "Phantom Blade Zero", "Sekiro: Shadows Die Twice"} <= set(gameid.names()), True)

print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
