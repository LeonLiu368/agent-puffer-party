"""Answer checking: normalize, alias lookup, small fuzzy match.

Krillion's FAQ says autocorrect is generous and also checks aliases, so an
answer one or two letters off an alias is accepted. This copies that, with
limits that keep a large bank from accepting wrong words (see max_edits).

Matcher v2 (after the v9 games): spaces, hyphens, a possessive 's and one
plural s no longer count as typos, and typo matching got stricter, because v1
matched different real things (Ugni to Ugli, Culantro to Cilantro, Crowberry
to Cowberry, Tubax to Tuba, Tambura to Tambora, Manichord to Monochord):
- no typos on words under 6 letters
- the first two letters must match
- one typo on words of 6-9 letters, two from 10 letters
- with one typo allowed, swapping one vowel for another is not a typo
- letters like ł, ø and ı count as l, o and i
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

MATCHER_VERSION = "v2"
VOWELS = set("aeiouy")

_ARTICLES = ("the ", "a ", "an ")


# letters that NFKD does not split into a base letter + accent
_LETTERS = str.maketrans({"ł": "l", "Ł": "l", "ø": "o", "Ø": "o", "đ": "d", "Đ": "d", "ı": "i", "ß": "ss",
                          "æ": "ae", "Æ": "ae", "œ": "oe", "Œ": "oe", "þ": "th", "Þ": "th", "ð": "d"})


def normalize(text: str) -> str:
    s = unicodedata.normalize("NFKD", text.translate(_LETTERS))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower().strip()
    s = s.replace("&", " and ").replace("+", " plus ").replace("#", " sharp ")
    s = re.sub(r"['\u2019]s\b", "", s)            # possessive: Pallas's cat = Pallas cat
    s = s.replace("'", "").replace("\u2019", "")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    for art in _ARTICLES:
        if s.startswith(art) and len(s) > len(art):
            s = s[len(art):]
            break
    return s


def compact(key: str) -> str:
    """Key without spaces and one trailing s: Star fruit = Starfruit, Cloves = Clove."""
    c = key.replace(" ", "")
    return c[:-1] if c.endswith("s") and len(c) > 3 else c


def max_edits(n: int) -> int:
    """Allowed typos for a key of length n."""
    if n <= 5:
        return 0
    if n <= 9:
        return 1
    return 2


def edit_distance(a: str, b: str, limit: int) -> int:
    """Damerau-Levenshtein (adjacent swaps), stops early past `limit`."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2: list[int] | None = None
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        best = cur[0]
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if (prev2 is not None and i > 1 and j > 1
                    and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]):
                cur[j] = min(cur[j], prev2[j - 2] + 1)
            best = min(best, cur[j])
        if best > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


@dataclass(frozen=True)
class Match:
    canonical: str | None   # the answer it counts as, or None
    kind: str               # "exact", "fuzzy" or "none"
    key: str = ""           # which normalized answer/alias it matched
    distance: int = 0


class Validator:
    """Maps any text to a canonical answer of one category."""

    def __init__(self, answers: dict[str, list[str]]):
        # answers: canonical -> aliases (canonical itself need not be listed)
        self._index: dict[str, str] = {}
        for canonical, aliases in answers.items():
            for name in [canonical, *aliases]:
                key = normalize(name)
                if key and key not in self._index:
                    self._index[key] = canonical
        self._keys = sorted(self._index)
        self._compact: dict[str, str] = {}
        for key, canonical in self._index.items():
            self._compact.setdefault(compact(key), canonical)

    def check(self, text: str) -> Match:
        key = normalize(text)
        if not key:
            return Match(None, "none")
        hit = self._index.get(key)
        if hit is not None:
            return Match(hit, "exact", key)
        hit = self._compact.get(compact(key))
        if hit is not None:
            return Match(hit, "exact", key)
        best: tuple[int, str] | None = None
        for k in self._keys:
            limit = max_edits(min(len(k), len(key)))
            if limit == 0 or k[:2] != key[:2]:  # typos rarely change the first two letters
                continue
            d = edit_distance(key, k, limit)
            if d == 1 and limit == 1 and _vowel_swap(key, k):
                continue                        # Tambura vs Tambora: another word, not a typo
            if d <= limit and (best is None or d < best[0]):
                best = (d, k)
        if best is None:
            return Match(None, "none")
        return Match(self._index[best[1]], "fuzzy", best[1], best[0])


def _vowel_swap(a: str, b: str) -> bool:
    """Same length, one position differs, and both letters there are vowels."""
    if len(a) != len(b):
        return False
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    return len(diff) == 1 and diff[0][0] in VOWELS and diff[0][1] in VOWELS
