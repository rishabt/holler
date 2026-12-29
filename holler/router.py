"""Work out which repo a dictated sentence is about.

No model call: names and aliases, then a fuzzy pass for dictation mistakes.
When it isn't sure it returns every candidate, and the caller asks.
"""

import re
from difflib import SequenceMatcher

from .config import Repo

FUZZY_THRESHOLD = 0.85
FUZZY_MIN_LENGTH = 5

_STATUS = re.compile(r"^(?:(?:agents?|jobs?) )?status$|^whats (?:running|going on)$")
_CANCEL = re.compile(r"^(?:cancel|never ?mind|forget it|stop)$")


def normalize(text: str) -> str:
    text = re.sub(r"['\u2019]", "", text.lower())
    return re.sub(r"[\W_]+", " ", text).strip()


def is_status(text: str) -> bool:
    return bool(_STATUS.match(normalize(text)))


def is_cancel(text: str) -> bool:
    return bool(_CANCEL.match(normalize(text)))


def match_repos(text: str, repos: dict[str, Repo]) -> list[str]:
    """Return matching repo names: one means certain, several means ask."""
    words = normalize(text).split()
    padded = f" {' '.join(words)} "

    exact: dict[str, str] = {}
    for repo in repos.values():
        phrases = [normalize(n) for n in (repo.name, *repo.aliases)]
        hits = [p for p in phrases if p and f" {p} " in padded]
        if hits:
            exact[repo.name] = max(hits, key=len)
    if exact:
        # "billing api" should beat "billing" when both are repos.
        return [
            name
            for name, phrase in exact.items()
            if not any(
                phrase != other and f" {phrase} " in f" {other} "
                for other in exact.values()
            )
        ]

    return [r.name for r in repos.values() if _fuzzy(words, r)]


def _fuzzy(words: list[str], repo: Repo) -> bool:
    for name in (repo.name, *repo.aliases):
        target = normalize(name).replace(" ", "")
        if len(target) < FUZZY_MIN_LENGTH:
            continue
        for size in (1, 2, 3):
            for i in range(len(words) - size + 1):
                heard = "".join(words[i : i + size])
                if SequenceMatcher(None, heard, target).ratio() >= FUZZY_THRESHOLD:
                    return True
    return False
