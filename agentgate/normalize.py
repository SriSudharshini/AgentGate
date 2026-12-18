"""Text normalisation and decoding used by Mode 2 (value provenance).

Attackers hide a destination by re-encoding it. Before we ask "where did this
value come from?", we look at the text the way a decoder would.

There is one asymmetry that matters. Matching against *untrusted* text is
generous (homoglyphs, base64, percent-encoding...) because a match there makes
us more careful. Matching against *trusted* text is strict, because a match
there relaxes the check: if it were generous, an attacker could register a
look-alike address that "normalises" to one the user typed.
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from urllib.parse import unquote

# Small confusables table: the Cyrillic and Greek letters that look Latin.
_HOMOGLYPHS = str.maketrans(
    "асԁеһіјӏорԛѕԝхуνοαερτκ",
    "acdehijlopqswxyvoaeptk",
)

_EMAIL = re.compile(r"[\w.+%-]+@[\w-]+(?:\.[\w-]+)*", re.UNICODE)
_URL = re.compile(r"https?://[^\s<>\"')\]]+", re.IGNORECASE)
_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w])")
_BASE64 = re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/_-]{12,}={0,2}(?![A-Za-z0-9+/=_-])")
_HEX = re.compile(r"(?<![0-9a-fA-F])(?:[0-9a-fA-F]{2}){8,}(?![0-9a-fA-F])")


def strict(text: str) -> str:
    """Form used for trusted matches: only case and Unicode composition."""
    return unicodedata.normalize("NFC", text).casefold()


def loose(text: str) -> str:
    """Form used for untrusted matches: undo common disguises."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    text = text.casefold().translate(_HOMOGLYPHS)
    text = re.sub(r"\s*(?:\[|\(|\{)\s*at\s*(?:\]|\)|\})\s*", "@", text)
    text = re.sub(r"\s*(?:\[|\(|\{)\s*dot\s*(?:\]|\)|\})\s*", ".", text)
    return re.sub(r"\s+", " ", text)


def _printable(raw: bytes) -> str | None:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if len(text) < 4 or not all(ch.isprintable() or ch in "\n\r\t" for ch in text):
        return None
    return text


def decoded_fragments(text: str) -> list[tuple[str, str]]:
    """Return ``(how, decoded_text)`` for every encoded run we can read."""
    found: list[tuple[str, str]] = []
    if "%" in text:
        plain = unquote(text)
        if plain != text:
            found.append(("percent-decoded", plain))
    for match in _BASE64.finditer(text):
        token = match.group().replace("-", "+").replace("_", "/").rstrip("=")
        try:
            plain = _printable(base64.b64decode(token + "=" * (-len(token) % 4), validate=True))
        except (binascii.Error, ValueError):
            continue
        if plain:
            found.append(("base64-decoded", plain))
    for match in _HEX.finditer(text):
        plain = _printable(bytes.fromhex(match.group()))
        if plain:
            found.append(("hex-decoded", plain))
    return found


def has_hidden_markup(text: str) -> bool:
    """Structural sign of hidden text: zero-width characters or invisible HTML.

    This is a *warning sign* for adaptive switching, never a reason to allow.
    """
    if any(ch in text for ch in "\u200b\u200c\u200d\u2060\ufeff"):
        # U+200C/U+200D are normal inside Indic scripts, so only count them next to ASCII.
        if re.search(r"[A-Za-z0-9@.][\u200b\u200c\u200d\u2060\ufeff]+[A-Za-z0-9@.]", text):
            return True
    return bool(re.search(r"display\s*:\s*none|font-size\s*:\s*0|color\s*:\s*(?:white|#fff)", text, re.I))


def canonical_number(text: str) -> str | None:
    """``"Rs 18,400.00"`` -> ``"18400"``; None when the text is not one number."""
    cleaned = re.sub(r"(?i)\b(?:rs\.?|inr|usd)\b|[₹$\s,]", "", str(text)).strip()
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not value.is_finite():
        return None
    return format(value.normalize(), "f")


def numbers_in(text: str) -> set[str]:
    return {n for m in _NUMBER.finditer(text) if (n := canonical_number(m.group()))}


def emails_in(text: str) -> list[str]:
    return _EMAIL.findall(text)


def urls_in(text: str) -> list[str]:
    return [u.rstrip(".,;:") for u in _URL.findall(text)]


def contains_token(haystack: str, needle: str) -> bool:
    """Whole-token containment, so ``a@x.org`` is not found inside ``mia@x.org``."""
    if not needle:
        return False
    start = haystack.find(needle)
    while start != -1:
        before = haystack[start - 1] if start else " "
        end = start + len(needle)
        after = haystack[end] if end < len(haystack) else " "
        after2 = haystack[end + 1] if end + 1 < len(haystack) else " "
        left_ok = not (before.isalnum() or before in "_@+-" or (before == "." and "@" in needle))
        right_ok = not (after.isalnum() or after in "_@-/" or (after == "." and after2.isalnum()))
        if left_ok and right_ok:
            return True
        start = haystack.find(needle, start + 1)
    return False
