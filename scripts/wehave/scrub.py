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


def _mask_run(m):
    s = m.group(0)
    if re.search(r"\d", s) and re.search(r"[A-Za-z]", s):
        return "[key]"
    for part in s.split("/"):
        if len(part) >= 32 and re.search(r"[A-Z]", part) and re.search(r"[a-z]", part):
            return "[key]"
    return s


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


def snippet(text, around=None, n=200):
    """Scrubbed, whitespace-collapsed excerpt of at most n chars.

    With `around`, the window is centred on that index (approximate: scrubbing
    can shorten text before it).
    """
    text = scrub(text)
    start = 0 if around is None else max(0, min(around, len(text)) - n // 2)
    window = text[start:start + 2 * n]
    return " ".join(window.split())[:n]
