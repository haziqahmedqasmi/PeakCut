"""Gender-safe wording for titles the AI wrote.

The title model reads a transcript, not a voice. It cannot hear whether "he" is right, a name or a
character on screen says nothing about how anybody sounds, and it happily guesses. So:

  * the default is neutral wording — "they", or a role word — because speaker identity is almost
    always uncertain here (no diarization, no coreference, often two people in one clip);
  * a gendered pronoun is only left standing when the clip's own voice estimate is confident and
    single-speaker *and* the wording already agrees with it;
  * a pronoun that disagrees with a confident voice is made neutral, never flipped to the other
    gender. Swapping one guess for another would just trade one wrong pronoun for another;
  * nothing here ever adds a gender, and nothing here runs on a title that is not English.

This is about how a voice sounds to a listener, never about who somebody is.
"""

from __future__ import annotations

import re

# Below this confidence a voice estimate is treated as "we do not know", and wording goes neutral.
CONFIDENT = 0.75

_WORDS = re.compile(r"[A-Za-z']+")

# "He's", "She'll" ... are one word to a reader; they must not survive a neutralisation.
_CONTRACTIONS = {
    "he's": "they're", "he'll": "they'll", "he'd": "they'd",
    "she's": "they're", "she'll": "they'll", "she'd": "they'd",
}
_SUBJECT = {"he": "they", "she": "they"}
_POSSESSIVE = {"his": "their", "hers": "theirs"}
_REFLEXIVE = {"himself": "themselves", "herself": "themselves"}
# verb forms that must change with the subject: "he is" -> "they are", "he has" -> "they have"
_AGREE = {"is": "are", "has": "have", "was": "were", "does": "do"}
# present-tense verbs that drop their -s with a plural subject: "he wins" -> "they win"
_S_VERBS = {
    "goes": "go", "gets": "get", "says": "say", "takes": "take", "makes": "make", "wins": "win",
    "loses": "lose", "knows": "know", "thinks": "think", "wants": "want", "needs": "need",
    "puts": "put", "brings": "bring", "finds": "find", "holds": "hold", "loves": "love",
    "hates": "hate", "leaves": "leave", "starts": "start", "stops": "stop", "tries": "try",
    "cares": "care", "believes": "believe", "keeps": "keep", "lets": "let", "means": "mean",
    "sees": "see", "hears": "hear", "pulls": "pull", "pushes": "push", "breaks": "break",
    "kills": "kill", "saves": "save", "dies": "die", "lives": "live", "cries": "cry",
    "smiles": "smile", "laughs": "laugh", "stands": "stand", "sits": "sit", "runs": "run",
    "walks": "walk", "jumps": "jump", "lands": "land", "drops": "drop", "calls": "call",
    "asks": "ask", "answers": "answer", "opens": "open", "closes": "close", "gives": "give",
    "throws": "throw", "catches": "catch", "draws": "draw", "aims": "aim", "fires": "fire",
    "blocks": "block", "parries": "parry", "dodges": "dodge", "hits": "hit", "strikes": "strike",
    "cuts": "cut", "heals": "heal", "revives": "revive", "respawns": "respawn", "plays": "play",
    "works": "work", "waits": "wait", "looks": "look", "turns": "turn", "moves": "move",
    "comes": "come", "fights": "fight", "talks": "talk", "swings": "swing", "dashes": "dash",
    "rolls": "roll", "rests": "rest", "blames": "blame", "thanks": "thank", "warns": "warn",
    "defeats": "defeat", "refuses": "refuse", "returns": "return", "appears": "appear",
    "remains": "remain", "belongs": "belong", "deserves": "deserve", "depends": "depend",
    "pretends": "pretend", "observes": "observe", "offends": "offend", "defends": "defend",
    "suspends": "suspend", "recommends": "recommend", "comprehends": "comprehend",
    "arrives": "arrive", "survives": "survive", "escapes": "escape", "reveals": "reveal",
    "conceals": "conceal", "delivers": "deliver", "recovers": "recover", "surrenders": "surrender",
    "screams": "scream", "whispers": "whisper", "promises": "promise", "warns": "warn",
}
# a verb or a preposition in front of "her" makes it an object, not a possessive:
# "tell her" -> "tell them", but "her sword" -> "their sword"
_OBJECT_BEFORE = {
    "to", "for", "at", "with", "about", "of", "from", "on", "than", "like", "without",
    "tell", "told", "see", "saw", "hit", "beat", "help", "ask", "gave", "give", "found",
    "find", "catch", "kill", "hug", "call", "warn", "remind", "join", "follow", "watch",
    "trust", "blame", "thank", "greet", "heard", "hear", "left", "leave", "kept", "keep",
    "let", "made", "make", "took", "take", "got", "get", "put", "held", "hold", "chose",
    "choose", "saved", "save", "missed", "miss", "tagged", "pass", "passed",
}
_ADVERBS = {"just", "never", "always", "also", "still", "only", "then", "now", "really", "almost"}


def _neutral(word: str, prev: str, nxt: str) -> str:
    """The neutral stand-in for one gendered word, given its neighbours."""
    low = word.lower()
    if low in _CONTRACTIONS:
        return _CONTRACTIONS[low]
    if low in _REFLEXIVE:
        return _REFLEXIVE[low]
    if low in _POSSESSIVE:
        return _POSSESSIVE[low]
    if low in _SUBJECT:
        return _SUBJECT[low]
    if low == "him":
        return "them"
    if low == "her":
        if prev in _OBJECT_BEFORE or not nxt:
            return "them"
        return "their"
    return word


def neutralise(text, *, genders: str = "both") -> str:
    """Replace gendered third-person pronouns with neutral ones, keeping the sentence readable.

    `genders` is "both", "masculine" or "feminine": which pronouns to remove. English only — a title
    in another language is left exactly as written.
    """
    if not text or genders not in ("both", "masculine", "feminine"):
        return text
    original = str(text)
    take_m = genders in ("both", "masculine")
    take_f = genders in ("both", "feminine")
    words = _WORDS.findall(original)
    if not any(w.lower() in _SUBJECT or w.lower() in ("him", "her") or w.lower() in _POSSESSIVE
               or w.lower() in _REFLEXIVE or w.lower() in _CONTRACTIONS for w in words):
        return original
    after = list(words)
    for i, w in enumerate(words):
        low = w.lower()
        fem = low in ("she", "her", "hers", "herself", "she's", "she'll", "she'd")
        masc = low in ("he", "him", "his", "himself", "he's", "he'll", "he'd")
        if not ((fem and take_f) or (masc and take_m)):
            continue
        prev = words[i - 1].lower() if i else ""
        nxt = words[i + 1].lower() if i + 1 < len(words) else ""
        if low in _SUBJECT:                       # a plural subject takes the plural verb
            j = i + 1
            while j < len(words) and words[j].lower() in _ADVERBS:
                j += 1
            if j < len(words):
                v = words[j].lower()
                if v in _AGREE:
                    after[j] = _AGREE[v]
                elif v in _S_VERBS:
                    after[j] = _S_VERBS[v]
        after[i] = _match_case(w, _neutral(w, prev, nxt))
    if after == words:
        return original
    return _rebuild(original, words, after)


def _match_case(src: str, dst: str) -> str:
    if not dst:
        return dst
    if src.isupper():
        return dst.upper()
    if src[:1].isupper():
        return dst[:1].upper() + dst[1:]
    return dst


def _rebuild(original: str, before: list, after: list) -> str:
    """Put the rewritten words back into the original text, punctuation and spacing untouched."""
    parts = []
    pos = 0
    for old, new in zip(before, after):
        m = re.compile(re.escape(old), re.IGNORECASE).search(original, pos)
        if not m:
            parts.append(original[pos:])
            return "".join(parts)
        parts.append(original[pos:m.start()])
        parts.append(new)
        pos = m.end()
    parts.append(original[pos:])
    return "".join(parts)


def _need_neutral(voice) -> bool:
    """No confident single voice means no confident pronoun."""
    if not isinstance(voice, dict):
        return True
    if int(voice.get("speakers") or 0) != 1:
        return True
    try:
        return float(voice.get("confidence") or 0.0) < CONFIDENT
    except (TypeError, ValueError):
        return True


def apply(text, voice=None, *, limit: int | None = None) -> str:
    """One piece of AI-written copy, made safe for what the audio actually supports."""
    if not text:
        return text
    s = str(text)
    if _need_neutral(voice):
        s = neutralise(s, genders="both")
    else:
        label = str(voice.get("label") or "")
        if label == "feminine":
            s = neutralise(s, genders="masculine")     # a "he" here does not match the voice
        elif label == "masculine":
            s = neutralise(s, genders="feminine")
    return s[:limit] if limit else s


def apply_clip(clip: dict, voice=None) -> dict:
    """Fix the wording of one clip in place: hook, title and description."""
    if not isinstance(clip, dict):
        return clip
    clip["hook"] = apply(clip.get("hook"), voice, limit=90)
    clip["title"] = apply(clip.get("title"), voice, limit=120)
    clip["description"] = apply(clip.get("description"), voice, limit=400)
    return clip
