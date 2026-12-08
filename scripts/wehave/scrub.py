"""Scrub secrets and personal details from text before it is printed."""
import getpass
import re

_KEY_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]+"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"A(?:KIA|SIA)[A-Z0-9]{16}"),
]
# 32+ key-like characters. Masked when they mix a digit and a letter, or when a 32+ stretch
# between slashes mixes upper and lower case (letters-only base64); plain words and paths are kept.
_LONG_RUN = re.compile(r"[A-Za-z0-9_\-+/=]{32,}")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_DIGITS = re.compile(r"\d{6,}")


def _key_like(s):
    if re.search(r"\d", s) and re.search(r"[A-Za-z]", s):
        return True
    return any(len(part) >= 32 and re.search(r"[A-Z]", part) and re.search(r"[a-z]", part)
               for part in s.split("/"))


def _mask_run(m):
    s = m.group(0)
    return "[key]" if _key_like(s) else s


def _user():
    try:
        return getpass.getuser()
    except Exception:
        return ""


def scrub(text):
    for pat in _KEY_PATTERNS:
        text = pat.sub("[key]", text)
    text = _LONG_RUN.sub(_mask_run, text)
    text = _EMAIL.sub("[email]", text)
    user = _user()
    if user:
        text = re.sub(r"/Users/" + re.escape(user) + r"(?=/|\b)", "~", text)
        text = re.sub(r"/home/" + re.escape(user) + r"(?=/|\b)", "~", text)
    text = _DIGITS.sub("[number]", text)
    return text


_PAD = 1500  # raw text kept around a snippet before scrubbing


def window(text, lo, hi):
    """(text[lo:hi] without a word cut in half at either edge, start index of what is kept).

    A secret cut in half can lose the part scrub() recognises it by, so a cut word is dropped.
    A window that is all one cut word is a piece of an over-long run: "[key]" if it looks like a
    key (the rule scrub() masks by), else kept as it is.
    """
    lo, hi = max(0, lo), min(len(text), hi)
    w, start = text[lo:hi], lo
    cut_lo = lo > 0 and not text[lo - 1].isspace() and w[:1] and not w[0].isspace()
    cut_hi = hi < len(text) and not text[hi].isspace() and w[-1:] and not w[-1].isspace()
    if (cut_lo or cut_hi) and not any(c.isspace() for c in w):
        return ("[key]" if _key_like(w) else w), lo
    if cut_lo:
        i = next(i for i, c in enumerate(w) if c.isspace())
        w, start = w[i:], lo + i
    if cut_hi:
        j = max(i for i, c in enumerate(w) if c.isspace())
        w = w[:j + 1]
    return w, start


def snippet(text, around=None, n=200):
    """Scrubbed, whitespace-collapsed excerpt of at most n chars.

    Only a bounded stretch of raw text is scrubbed, so long text stays cheap. With `around`,
    the window is centred on that index (approximate: scrubbing can shorten text before it).
    """
    centre = 0 if around is None else max(0, min(around, len(text)))
    raw, start = window(text, centre - _PAD if around is not None else 0, centre + 2 * n + _PAD)
    text = scrub(raw)
    if around is not None:
        around = max(0, centre - start)
    begin = 0 if around is None else max(0, min(around, len(text)) - n // 2)
    piece = text[begin:begin + 2 * n]
    return " ".join(piece.split())[:n]
