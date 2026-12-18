"""Tiny reader for the WordNet noun database (data.noun), no dependencies.

Get the files once from npm (WordNet 3.0, Princeton license):

    npm pack wordnet-db && tar xzf wordnet-db-*.tgz    # -> package/dict/data.noun
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Synset:
    offset: str
    lemmas: list[str]
    gloss: str
    hypo: list[str] = field(default_factory=list)     # hyponyms + instance hyponyms
    hyper: list[str] = field(default_factory=list)


class WordNet:
    def __init__(self, dict_dir: str | Path):
        self.syn: dict[str, Synset] = {}
        self.by_lemma: dict[str, list[str]] = {}
        for line in (Path(dict_dir) / "data.noun").read_text(encoding="latin-1").splitlines():
            if line.startswith(" "):                  # license header
                continue
            head, _, gloss = line.partition(" | ")
            t = head.split()
            off, n = t[0], int(t[3], 16)
            words = [t[4 + 2 * k].replace("_", " ") for k in range(n)]
            words = [w.split("(")[0] for w in words]  # "boot(a)" markers
            i = 4 + 2 * n
            p = int(t[i]); i += 1
            s = Synset(off, words, gloss.strip())
            for _ in range(p):
                sym, tgt, pos = t[i], t[i + 1], t[i + 2]
                i += 4
                if pos != "n":
                    continue
                if sym in ("~", "~i"):
                    s.hypo.append(tgt)
                elif sym in ("@", "@i"):
                    s.hyper.append(tgt)
            self.syn[off] = s
            for w in words:
                self.by_lemma.setdefault(w.lower(), []).append(off)

    def find(self, lemma: str, gloss_has: str = "") -> Synset:
        """The noun sense of a word; gloss_has picks among senses."""
        for off in self.by_lemma.get(lemma.lower(), []):
            if gloss_has.lower() in self.syn[off].gloss.lower():
                return self.syn[off]
        raise KeyError(f"{lemma!r} ({gloss_has!r}) not in WordNet")

    def below(self, s: Synset) -> list[Synset]:
        """Every synset under s (s excluded)."""
        seen, todo, out = {s.offset}, list(s.hypo), []
        while todo:
            off = todo.pop()
            if off in seen:
                continue
            seen.add(off)
            out.append(self.syn[off])
            todo.extend(self.syn[off].hypo)
        return out
