"""One half-open frame grid. Quantize endpoints, not independent lengths."""
from fractions import Fraction

RATES = {s: float(Fraction(s)) for s in ("24000/1001", "30000/1001", "23.976", "29.97")}


def rate_text(fps):
    return next((s for s, v in RATES.items() if v == fps), str(fps))


def boundary(seconds, fps):
    # Keep nearest/even ties used by existing shot lists.
    return round(seconds * fps)


def window(start, end, fps):
    first = boundary(start, fps)
    return first / fps, boundary(end, fps) - first


def samples(start, duration, rate):
    a = round(start * rate)
    return a, round((start + duration) * rate) - a
