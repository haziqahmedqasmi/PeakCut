"""Game and genre profile data.

Profiles are data, not code: adding a game is a row here. A profile says which events matter, which HUD
regions to read when OCR is available, and how much context a highlight keeps. It never claims a game
PeakCut has not seen evidence for.
"""
from __future__ import annotations

# key -> label, event kinds worth keeping, lead/tail seconds, notes
GENRES = {
    "generic": {
        "label": "Generic gameplay",
        "kinds": ["combat", "impact", "explosion", "victory", "chase", "stunt", "fail", "glitch", "action", "unknown"],
        "lead": 4.0, "tail": 5.0,
        "notes": "No game-specific claim. Only measured picture and sound events.",
    },
    "soulslike": {
        "label": "Soulslike / action RPG",
        "kinds": ["boss_intro", "boss_phase", "boss_victory", "death", "respawn", "boss_reset",
                  "combat", "impact", "victory", "fail", "discovery"],
        "lead": 5.0, "tail": 7.0,
        "notes": "Attempts and phases need explicit HUD, death/respawn or boss evidence; never inferred from a scene cut.",
    },
    "battle_royale": {
        "label": "Battle royale / survival shooter",
        "kinds": ["match_start", "match_end", "kill", "knockdown", "squad_wipe", "revive",
                  "zone_change", "combat", "impact", "victory", "fail"],
        "lead": 3.0, "tail": 4.0,
        "notes": "A kill-feed entry is not proof of the player's own kill unless the feed or HUD evidence says so.",
    },
    "open_world": {
        "label": "Open world / story",
        "kinds": ["mission", "mission_complete", "discovery", "cutscene", "story", "choice", "dialogue",
                  "combat", "chase", "impact", "fail", "glitch"],
        "lead": 6.0, "tail": 8.0,
        "notes": "Slow exploration and dialogue are kept when labelled; a measured stretch that is mostly "
                 "talking with little action is kept as a dialogue clue, never as a claim about the story.",
    },
    "shooter": {
        "label": "Competitive shooter",
        "kinds": ["kill", "knockdown", "combat", "impact", "explosion", "victory", "fail"],
        "lead": 3.0, "tail": 4.0,
        "notes": "Objective and round events need labels from HUD/OCR or a validated vision answer.",
    },
    "racing": {
        "label": "Racing",
        "kinds": ["overtake", "drift", "jump", "crash", "finish", "lap", "victory", "fail"],
        "lead": 4.0, "tail": 5.0,
        "notes": "Finish and overtake need position/lap evidence; a fast sequence alone is not one.",
    },
    "sports": {
        "label": "Sports",
        "kinds": ["goal", "assist", "save", "penalty", "comeback", "victory", "fail"],
        "lead": 5.0, "tail": 6.0,
        "notes": "Score and match events need scoreboard evidence or a validated vision answer.",
    },
    "fighting": {
        "label": "Fighting",
        "kinds": ["combo", "finisher", "perfect_round", "knockout", "round_start", "victory", "fail"],
        "lead": 3.0, "tail": 4.0,
        "notes": "Round and knockout events need round/health evidence; a burst alone stays combat.",
    },
    "survival_horror": {
        "label": "Survival / horror",
        "kinds": ["scare", "survival", "craft", "build", "puzzle", "combat", "discovery", "story", "fail"],
        "lead": 5.0, "tail": 7.0,
        "notes": "Quiet tension and resource milestones are valid; they need labels, not loudness.",
    },
}

# game name -> aliases, genre. Names match studio/games.py where possible.
GAMES = [
    ("Elden Ring", ["elden ring"], "soulslike"),
    ("Dark Souls", ["dark souls", "dark souls iii", "dark souls 3"], "soulslike"),
    ("Sekiro: Shadows Die Twice", ["sekiro", "sekiro shadows die twice"], "soulslike"),
    ("Lies of P", ["lies of p"], "soulslike"),
    ("Black Myth Wukong", ["black myth", "black myth wukong", "wukong"], "soulslike"),
    ("Nioh", ["nioh", "nioh 2"], "soulslike"),
    ("BGMI", ["bgmi", "battlegrounds mobile india"], "battle_royale"),
    ("PUBG", ["pubg", "playerunknown", "pubg mobile", "pubg battlegrounds"], "battle_royale"),
    ("Call of Duty: Warzone", ["warzone", "call of duty warzone"], "battle_royale"),
    ("Fortnite", ["fortnite"], "battle_royale"),
    ("Apex Legends", ["apex legends", "apex"], "battle_royale"),
    ("Free Fire", ["free fire", "freefire"], "battle_royale"),
    ("Grand Theft Auto V", ["gta v", "gta 5", "gta5", "grand theft auto v", "gta online"], "open_world"),
    ("Grand Theft Auto VI", ["gta vi", "gta 6", "gta6", "grand theft auto vi"], "open_world"),
    ("Red Dead Redemption 2", ["red dead redemption 2", "rdr2"], "open_world"),
    ("The Witcher 3", ["witcher 3", "the witcher 3"], "open_world"),
    ("Cyberpunk 2077", ["cyberpunk 2077", "cyberpunk"], "open_world"),
    ("Skyrim", ["skyrim", "the elder scrolls v"], "open_world"),
    ("Horizon", ["horizon zero dawn", "horizon forbidden west"], "open_world"),
    ("Ghost of Tsushima", ["ghost of tsushima"], "open_world"),
    ("Call of Duty", ["call of duty", "cod"], "shooter"),
    ("Battlefield", ["battlefield"], "shooter"),
    ("Valorant", ["valorant"], "shooter"),
    ("Counter-Strike", ["counter-strike", "counter strike", "cs2", "csgo"], "shooter"),
    ("Rainbow Six Siege", ["rainbow six siege", "r6 siege", "r6"], "shooter"),
    ("Overwatch", ["overwatch", "overwatch 2"], "shooter"),
    ("Forza Horizon", ["forza horizon", "forza"], "racing"),
    ("Gran Turismo", ["gran turismo"], "racing"),
    ("F1", ["f1", "formula 1"], "racing"),
    ("Need for Speed", ["need for speed", "nfs"], "racing"),
    ("The Crew", ["the crew"], "racing"),
    ("EA Sports FC", ["ea sports fc", "fifa", "fc 24", "fc 25"], "sports"),
    ("eFootball", ["efootball", "pes"], "sports"),
    ("NBA 2K", ["nba 2k"], "sports"),
    ("WWE 2K", ["wwe 2k"], "sports"),
    ("Cricket", ["cricket", "cricket 24"], "sports"),
    ("Tekken", ["tekken"], "fighting"),
    ("Mortal Kombat", ["mortal kombat", "mk1", "mk11"], "fighting"),
    ("Street Fighter", ["street fighter", "sf6"], "fighting"),
    ("Resident Evil", ["resident evil", "re village", "re4"], "survival_horror"),
    ("Silent Hill", ["silent hill"], "survival_horror"),
    ("Dead by Daylight", ["dead by daylight", "dbd"], "survival_horror"),
    ("ARK", ["ark survival", "ark"], "survival_horror"),
    ("Palworld", ["palworld"], "survival_horror"),
    ("Minecraft", ["minecraft"], "survival_horror"),
    ("Helldivers 2", ["helldivers 2", "helldivers"], "shooter"),
    ("Phantom Blade Zero", ["phantom blade zero", "phantombladezero", "phantom blade"], "soulslike"),
    ("The Last of Us", ["the last of us", "the last of us part i", "the last of us part ii", "tlou", "tlou2"], "open_world"),
    ("God of War", ["god of war", "gow", "god of war ragnarok"], "open_world"),
    ("Detroit: Become Human", ["detroit become human", "detroit"], "open_world"),
    ("Until Dawn", ["until dawn"], "survival_horror"),
]

# Optional, lightweight game hints for sequence boundaries that a generic measured pass cannot prove
# without OCR/HUD labels. They are hints, not detectors: the sequence still carries its measured evidence
# and is flagged for review. Unknown games never get an invented hint.
SEQUENCE_HINTS = {
    "phantombladezero": {
        "gauntlets": [{"start": 1470.0, "end": 1914.0, "title": "Puppet Scavenger gauntlet"}],
        "story": [
            {"start": 300.0, "end": 540.0, "title": "Mountain Journey", "kind": "journey"},
            {"start": 540.0, "end": 857.0, "title": "The Farewell", "kind": "story_chapter"},
            {"start": 900.0, "end": 1200.0, "title": "The Summit", "kind": "story_chapter"},
            {"start": 1200.0, "end": 1470.0, "title": "The Herald's Warning", "kind": "story_chapter"},
            {"start": 1876.0, "end": 1945.0, "title": "Long Tu's End", "kind": "story_chapter"},
            {"start": 2418.0, "end": 2533.0, "title": "Journey to the Final Battle", "kind": "journey"},
            {"start": 4498.0, "end": 4806.0, "title": "Epilogue", "kind": "epilogue"},
        ],
    },
}
