"""Speech-to-text normalisation: spoken digits, filler words, spelled-out letters.

Voice transcripts are adversarial in a specific way: a leaked card number rarely
arrives as '4111111111111111'. It arrives as 'four one one one, uh, one one...'.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

DIGIT_WORDS = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}
# Words that may sit *inside* a spoken number without ending it.
FILLERS = frozenset({"uh", "um", "umm", "er", "dash", "hyphen", "space", "then", "next", "and"})

_TOKEN = re.compile(r"[a-z]+(?:'[a-z]+)*|\d+")  # keeps contractions whole: can't, don't


@dataclass(frozen=True, slots=True)
class DigitScan:
    runs: tuple[str, ...]  # digit strings, spoken or numeric, in order
    starts_with_run: bool  # first token of the turn belongs to a run
    ends_with_run: bool  # last token of the turn belongs to a run


_EMPTY = DigitScan((), False, False)


def tokens(lower_text: str) -> list[str]:
    return _TOKEN.findall(lower_text)


def scan_digits(lower_text: str) -> DigitScan:
    toks = _TOKEN.findall(lower_text)
    if not toks:
        return _EMPTY
    runs: list[str] = []
    first_start = -1
    last_end = -1
    cur: list[tuple[str, bool]] = []  # (char, is_oh)
    cur_start = -1
    cur_end = -1

    def close() -> None:
        nonlocal cur, cur_start, cur_end, first_start, last_end
        if cur:
            chars = cur
            # 'oh' is ambiguous ("oh I see"): never let it start or end a run.
            lo, hi = 0, len(chars)
            while lo < hi and chars[lo][1]:
                lo += 1
            while hi > lo and chars[hi - 1][1]:
                hi -= 1
            if hi > lo:
                runs.append("".join(c for c, _ in chars[lo:hi]))
                if len(runs) == 1:
                    first_start = cur_start if lo == 0 else -2
                last_end = cur_end if hi == len(chars) else -2
        cur, cur_start, cur_end = [], -1, -1

    for i, tk in enumerate(toks):
        if tk.isdigit():
            if not cur:
                cur_start = i
            cur.extend((c, False) for c in tk)
            cur_end = i
        elif tk in DIGIT_WORDS:
            if not cur:
                cur_start = i
            cur.append((DIGIT_WORDS[tk], tk == "oh"))
            cur_end = i
        elif tk in FILLERS and cur:
            continue
        else:
            close()
    close()
    n = len(toks)
    return DigitScan(tuple(runs), first_start == 0, last_end == n - 1) if runs else _EMPTY


def spelled_sequences(lower_text: str) -> list[str]:
    """Sequences of single-character tokens ('a b c d e one two three four f') -> 'ABCDE1234F'."""
    out: list[str] = []
    cur: list[str] = []
    for tk in _TOKEN.findall(lower_text):
        if len(tk) == 1 and tk.isalpha():
            cur.append(tk.upper())
        elif tk in DIGIT_WORDS and tk != "oh":
            cur.append(DIGIT_WORDS[tk])
        elif tk.isdigit():
            cur.append(tk)
        elif tk in FILLERS and cur:
            continue
        else:
            if len(cur) >= 10:
                out.append("".join(cur))
            cur = []
    if len(cur) >= 10:
        out.append("".join(cur))
    return out
