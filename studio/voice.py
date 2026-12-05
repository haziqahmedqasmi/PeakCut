"""An honest, local read of how a voice sounds — never of who somebody is.

PeakCut has no speaker diarization and no gender model, and it is not going to pretend otherwise.
What it does have is the clip's own samples, so this module estimates a fundamental frequency (pitch)
over the voiced parts of a stretch of speech and reports a *presentation*: how that voice tends to
sound to a listener, with a confidence.

This is an acoustic estimate, not an identity:

  * it says nothing about a person's gender, only about pitch;
  * a narrator over a character, two people in one clip, or a processed game voice all make it unsure,
    and unsure is the answer it gives;
  * it never names a real person, and it never runs unless a clip actually has speech in it.

Everything else in PeakCut treats the estimate as a hint. The only thing that may act on it is the
title wording (`studio/titles.py`), and that only ever *removes* a pronoun, never invents one.
"""

from __future__ import annotations

import numpy as np

RATE = 16000
FRAME = 0.04                 # seconds per pitch frame
HOP = 0.02                   # seconds between pitch frames
FLOOR_DB = 150.0             # RMS in 16-bit units below this is background, not a voice
VOICED_MIN = 0.35            # autocorrelation that counts a frame as voiced
MIN_VOICED = 0.45            # seconds of voiced speech needed before anything is said
FEMININE_ABOVE = 170.0       # Hz: median pitch at or above this sounds feminine to most listeners
MASCULINE_BELOW = 115.0      # Hz: median pitch at or below this sounds masculine
BIMODAL_GAP = 80.0           # Hz: two pitch masses this far apart are probably two speakers
BIMODAL_SHARE = 0.22         # share of voiced frames each mass needs to count as a speaker


def _frame_f0(frame: np.ndarray, rate: int) -> float:
    """Pitch of one frame by autocorrelation, 0 when there is none to be had."""
    x = frame - float(np.mean(frame))
    if x.size < 16 or float(np.max(np.abs(x))) <= 0:
        return 0.0
    lo = max(2, int(rate / 400.0))          # 400 Hz
    hi = min(x.size - 1, int(rate / 70.0))  # 70 Hz
    if hi <= lo:
        return 0.0
    n = int(1 << (int(x.size - 1).bit_length()))
    spec = np.fft.rfft(x, n)
    ac = np.fft.irfft(spec * np.conj(spec), n)[: x.size]
    if ac[0] <= 0:
        return 0.0
    seg = ac[lo:hi + 1]
    if seg.size < 2:
        return 0.0
    k = int(np.argmax(seg)) + lo
    if ac[k] / ac[0] < VOICED_MIN:
        return 0.0
    return float(rate) / float(k)


def _masses(f0: np.ndarray) -> list:
    """Two pitch masses (Hz centres) when the voiced frames are clearly split in two."""
    if f0.size < 12:
        return []
    bins = np.arange(70.0, 360.0, 20.0)
    hist, edges = np.histogram(f0, bins=bins)
    total = float(hist.sum() or 1)
    peaks = []
    for i in range(1, len(hist) - 1):
        if hist[i] >= hist[i - 1] and hist[i] >= hist[i + 1] and hist[i] / total >= BIMODAL_SHARE:
            peaks.append((float(edges[i] + 10.0), int(hist[i])))
    peaks.sort(key=lambda p: -p[1])
    if len(peaks) >= 2 and abs(peaks[0][0] - peaks[1][0]) >= BIMODAL_GAP:
        return [peaks[0][0], peaks[1][0]]
    return []


def presentation(pcm, rate: int = RATE) -> dict:
    """How the voice in this sound tends to sound: label, confidence, pitch, speaker count.

    Returns `{"label": "feminine"|"masculine"|"uncertain", "confidence": 0..1, "f0": Hz or None,
    "voiced": seconds, "speakers": 0|1|2}`. `speakers` is 2 when two pitch masses are present (two
    people, or one voice over another) — in that case the label is always "uncertain".
    """
    empty = {"label": "uncertain", "confidence": 0.0, "f0": None, "voiced": 0.0, "speakers": 0}
    try:
        x = np.asarray(pcm)
    except (TypeError, ValueError):
        return empty
    if x.ndim > 1:
        x = x.reshape(-1)
    if x.size == 0:
        return empty
    if x.dtype != np.float32 and x.dtype != np.float64:
        x = x.astype(np.float32) / 32768.0
    x = np.asarray(x, dtype=np.float32)
    frame_n = max(16, int(rate * FRAME))
    hop_n = max(1, int(rate * HOP))
    if x.size < frame_n:
        return empty
    count = 1 + (x.size - frame_n) // hop_n
    f0s = []
    for i in range(count):
        a = i * hop_n
        frame = x[a:a + frame_n]
        if frame.size < frame_n:
            break
        if float(np.sqrt(np.mean(frame * frame))) * 32768.0 < FLOOR_DB:
            continue                                  # quiet: background, not a voice
        f = _frame_f0(frame, rate)
        if f > 0:
            f0s.append(f)
    voiced = len(f0s) * HOP
    if voiced < MIN_VOICED:
        return empty
    f0 = np.asarray(f0s, dtype=np.float32)
    med = float(np.median(f0))
    masses = _masses(f0)
    if len(masses) >= 2:
        return {"label": "uncertain", "confidence": 0.2, "f0": round(med, 1),
                "voiced": round(voiced, 2), "speakers": 2}
    if med >= FEMININE_ABOVE:
        conf = float(np.clip(0.62 + (med - FEMININE_ABOVE) / 60.0, 0.62, 0.92))
        label = "feminine"
    elif med <= MASCULINE_BELOW:
        conf = float(np.clip(0.62 + (MASCULINE_BELOW - med) / 40.0, 0.62, 0.92))
        label = "masculine"
    else:
        return {"label": "uncertain", "confidence": 0.3, "f0": round(med, 1),
                "voiced": round(voiced, 2), "speakers": 1}
    # A voice that only shows up for a moment, or jumps around wildly, is not something to be sure of.
    spread = float(np.percentile(f0, 75) - np.percentile(f0, 25))
    stable = float(np.clip(1.0 - max(0.0, spread - 60.0) / 120.0, 0.4, 1.0))
    cover = float(np.clip(voiced / 1.5, 0.5, 1.0))
    return {"label": label, "confidence": round(conf * stable * cover, 3), "f0": round(med, 1),
            "voiced": round(voiced, 2), "speakers": 1}


def for_span(audio, start: float, end: float, *, base: int = 0, rate: int = RATE) -> dict:
    """The presentation of one clip's own audio, from the job's decoded samples.

    `base` is the sample index in `audio` that corresponds to video time 0 (0 for the whole file).
    """
    empty = {"label": "uncertain", "confidence": 0.0, "f0": None, "voiced": 0.0, "speakers": 0}
    if audio is None:
        return empty
    try:
        a = max(0, int(start * rate) - int(base))
        b = min(len(audio), int(end * rate) - int(base))
    except (TypeError, ValueError):
        return empty
    if b - a < int(rate * 0.5):
        return empty
    return presentation(audio[a:b], rate=rate)
