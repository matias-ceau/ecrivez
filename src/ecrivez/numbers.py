"""Point out the doses, dates and measures of a note that its source does not hold.

Only absence is checked: a number that is in the source but given to the wrong drug passes.
Nothing is corrected, the doctor decides.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from itertools import pairwise

HEADING = "À vérifier, nombres ou dates absents de la source :"

SMALL = {
    word: n
    for n, word in enumerate(
        [
            "zero",
            "un",
            "deux",
            "trois",
            "quatre",
            "cinq",
            "six",
            "sept",
            "huit",
            "neuf",
            "dix",
            "onze",
            "douze",
            "treize",
            "quatorze",
            "quinze",
            "seize",
        ]
    )
} | {"une": 1}
TENS = {
    "vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60,
    "septante": 70, "huitante": 80, "octante": 80, "nonante": 90,
}  # fmt: skip
GROUPS = {
    "dizaine": 10, "douzaine": 12, "quinzaine": 15, "vingtaine": 20, "trentaine": 30,
    "quarantaine": 40, "cinquantaine": 50, "soixantaine": 60, "centaine": 100,
}  # fmt: skip
ORDINAL_STEMS = {"quatr": "quatre", "cinqu": "cinq", "neuv": "neuf"} | {
    word[:-1]: word for word in (*SMALL, *TENS) if word.endswith("e")
}
MONTHS = [
    "janvier",
    "fevrier",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "aout",
    "septembre",
    "octobre",
    "novembre",
    "decembre",
]
DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]

# unit -> (what it measures, size). Only physical units: tablets or drops are often reworded.
UNITS: dict[str, tuple[str, Fraction]] = {}
for _kind, _size, _names in (
    ("masse", Fraction(1, 1000), "µg mcg microgramme microgrammes"),
    ("masse", Fraction(1), "mg milligramme milligrammes"),
    ("masse", Fraction(1000), "g gr gramme grammes"),
    ("masse", Fraction(1_000_000), "kg kilo kilos kilogramme kilogrammes"),
    ("volume", Fraction(1), "ml millilitre millilitres"),
    ("volume", Fraction(10), "cl centilitre centilitres"),
    ("volume", Fraction(1000), "l litre litres"),
    ("longueur", Fraction(1), "mm millimetre millimetres"),
    ("longueur", Fraction(10), "cm centimetre centimetres"),
    ("longueur", Fraction(1000), "m metre metres"),
    ("temps", Fraction(1), "min mn minute minutes"),
    ("temps", Fraction(60), "h heure heures"),
    ("temps", Fraction(1440), "j jour jours"),
    ("temps", Fraction(10080), "semaine semaines"),
    ("mois", Fraction(1), "mois"),
    ("mois", Fraction(12), "an ans annee annees"),
    ("part", Fraction(1), "%"),
):
    UNITS |= dict.fromkeys(_names.split(), (_kind, _size))
FORTNIGHT = {Fraction(8): Fraction(1), Fraction(15): Fraction(2)}  # "quinze jours", two weeks

TOKEN = re.compile(r"\d{1,3}(?:[ \xa0\u202f]\d{3})+(?!\d)|\d+(?:[.,]\d+)?|½|%|[a-zµ]+")
NUMERIC_DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b")
SHORT_DATE = re.compile(r"\b\d{1,2}/(\d{1,2})\b")
LIST_MARK = re.compile(r"^[ \t]*\d{1,2}[.)](?=\s)", re.MULTILINE)
SOFTWARE_MARK = re.compile(r"\[[^\]\n]*\]")  # "[tranche 2 inaudible]": nobody said it


@dataclass(frozen=True)
class Token:
    text: str
    start: int
    end: int
    close: bool  # only spaces or hyphens since the previous token


@dataclass(frozen=True)
class Number:
    value: Fraction
    unit: str | None
    start: int
    end: int
    article: bool = False  # "un", "une": a number only when a unit follows
    spelled: str = ""  # its digits, when a whole number
    close: bool = False  # nothing but spaces or hyphens since the previous number


def _fold(text: str) -> str:
    """Lower case without accents, character for character so that positions still match."""
    return "".join(unicodedata.normalize("NFD", c.lower())[0] for c in text)


def _tokens(folded: str) -> list[Token]:
    found: list[Token] = []
    end = 0
    for m in TOKEN.finditer(folded):
        gap = folded[end : m.start()]
        found.append(Token(m[0], m.start(), m.end(), not gap.strip(" -\u2010\u2011\xa0\u202f")))
        end = m.end()
    return found


class _Reader:
    """Reads numbers, in digits or in French words, from a list of tokens."""

    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.i = 0

    def peek(self, ahead: int = 0) -> str:
        """The next word, if it belongs to the same run of words."""
        i = self.i + ahead
        if i >= len(self.tokens) or (i > 0 and not self.tokens[i].close):
            return ""
        return self.tokens[i].text

    def small(self) -> int | None:
        """0 to 19."""
        n = SMALL.get(self.peek())
        if n is None:
            return None
        self.i += 1
        if n == 10 and SMALL.get(self.peek()) in (7, 8, 9):
            n += SMALL[self.peek()]
            self.i += 1
        return n

    def below_100(self) -> int | None:
        if self.peek() == "quatre" and self.peek(1) in ("vingt", "vingts"):
            self.i += 2
            tens = 80
        elif self.peek() in TENS:
            tens = TENS[self.peek()]
            self.i += 1
        else:
            return self.small()
        before = self.i
        if self.peek() == "et":
            self.i += 1
            if self.peek() not in ("un", "une", "onze"):
                self.i = before
                return tens
        unit = self.small()
        if unit is None or not 0 < unit < (20 if tens in (60, 80) else 10):
            self.i = before
            return tens
        return tens + unit

    def below_1000(self) -> int | None:
        before = self.i
        n = 1 if self.peek() in ("cent", "cents") else self.below_100()
        if n and n < 20 and self.peek() in ("cent", "cents"):
            self.i += 1
            return n * 100 + (self.rest(self.below_100) or 0)
        if n is None:
            self.i = before
        return n

    def rest(self, read: Callable[[], int | None]) -> int | None:
        """What follows "cent" or "mille", unless it is a "zéro", said on its own."""
        return read() if self.peek() != "zero" else None

    def words(self) -> int | None:
        n = 1 if self.peek() in ("mille", "mil") else self.below_1000()
        if n is not None and self.peek() in ("mille", "mil"):
            self.i += 1
            return n * 1000 + (self.rest(self.below_1000) or 0)
        return n

    def ordinal(self) -> int | None:
        word = self.tokens[self.i].text
        stem = word.removesuffix("s").removesuffix("ieme")
        if stem == word.removesuffix("s"):
            return None
        stem = ORDINAL_STEMS.get(stem, stem)
        return SMALL.get(stem) or TENS.get(stem)

    def decimals(self) -> str:
        """What follows "virgule": "zéro cinq" is 05."""
        zeros = ""
        while self.peek() == "zero":
            zeros += "0"
            self.i += 1
        if self.peek().isdigit():
            self.i += 1
            return zeros + self.tokens[self.i - 1].text
        n = self.words()
        return zeros + ("" if n is None else str(n))

    def unit(self) -> str | None:
        i = self.i
        if i < len(self.tokens) and self.tokens[i].text in ("d", "de"):
            i += 1  # "un quart d'heure", "une quinzaine de jours"
        if i >= len(self.tokens):
            return None
        if self.peek() == "pour" and self.peek(1) == "cent":
            self.i += 2
            return "%"
        if self.tokens[self.i].close and self.tokens[i].text in UNITS:
            self.i = i + 1
            return self.tokens[i].text
        return None

    def half(self) -> bool:
        if self.peek() == "et" and self.peek(1) in ("demi", "demie"):
            self.i += 2
            return True
        return False


def _read(tokens: list[Token]) -> Iterator[Number]:
    r = _Reader(tokens)
    last = -1  # index of the token after the previous number
    while r.i < len(tokens):
        first = r.i
        token = tokens[first]
        # A number may start after any punctuation: the first token is read as if it were close.
        tokens[first] = Token(token.text, token.start, token.end, True)
        article, spelled = False, ""
        value: Fraction | None = None
        if token.text[0].isdigit():
            r.i += 1
            digits = re.sub(r"[ \xa0\u202f]", "", token.text).replace(",", ".")
            value, spelled = Fraction(digits), digits if digits.isdigit() else ""
        elif token.text in ("½", "demi", "demie"):
            r.i += 1
            value = Fraction(1, 2)
        elif token.text in ("un", "une") and r.peek(1) in ("demi", "demie"):
            r.i += 2
            value = Fraction(1, 2)
        elif token.text == "quart":
            r.i += 1
            value = Fraction(1, 4)
        elif token.text in GROUPS or r.ordinal():
            value = Fraction(GROUPS.get(token.text) or r.ordinal() or 0)
            r.i += 1
        elif (n := r.words()) is not None:
            value, spelled = Fraction(n), str(n)
            article = r.i == first + 1 and token.text in ("un", "une")
            if article and r.peek() == "quart":
                value, article, spelled = Fraction(1, 4), False, ""
                r.i += 1
        if value is None:
            tokens[first] = token
            r.i = first + 1
            continue
        if spelled and r.peek() in ("virgule", "point"):
            before = r.i
            r.i += 1
            if decimals := r.decimals():
                value, spelled, article = Fraction(f"{value}.{decimals}"), "", False
            else:
                r.i = before
        if r.peek() in ("quart", "quarts"):
            value, spelled = value / 4, ""
            r.i += 1
        half = r.half()
        unit = r.unit()
        if half or (unit and r.half()):
            value, spelled, article = value + Fraction(1, 2), "", False
        close = token.close and last == first
        last = r.i
        yield Number(
            value, unit, token.start, tokens[r.i - 1].end, article and not unit, spelled, close
        )


def _said(folded: str) -> list[Number]:
    """Every number the source holds, with the other ways of understanding it."""
    said = list(_read(_tokens(folded)))
    for a, b in pairwise(list(said)):
        if not (a.spelled and b.spelled and b.close):
            continue
        # "cinquante-deux kilos quatre", "un mètre soixante-cinq", "trente-sept cinq"
        joined = Fraction(f"{a.spelled}.{b.spelled}")
        said.append(Number(joined, a.unit or b.unit, a.start, b.end))
        if not a.unit and len(b.spelled) > 1:  # "31-14"
            said.append(Number(Fraction(a.spelled + b.spelled), b.unit, a.start, b.end))
    for m in re.finditer(r"\d{1,3}(?:[ \xa0\u202f]\d{3})+", folded):  # or numbers side by side
        said += [Number(Fraction(d), None, m.start(), m.end()) for d in re.findall(r"\d+", m[0])]
    for pattern, value, unit in (
        (r"\bmidi\b", 12, "h"),
        (r"\bminuit\b", 0, "h"),
        (r"\bminuit\b", 24, "h"),
        (r"\bmatin,? (?:le )?midi,? (?:et )?(?:le )?soir\b", 3, None),
        (r"\bmatin et (?:le )?soir\b", 2, None),
    ):
        if re.search(pattern, folded):
            said.append(Number(Fraction(value), unit, 0, 0))
    return said


def _same(noted: Number, said: Number) -> bool:
    if noted.unit is None:
        return noted.value == said.value
    if said.unit is None:
        return noted.value == said.value and not said.article
    kind, size = UNITS[noted.unit]
    other, other_size = UNITS[said.unit]
    if kind != other:
        return False
    if noted.value * size == said.value * other_size:
        return True
    return size == 1440 and other_size == 10080 and FORTNIGHT.get(noted.value) == said.value


def _excerpt(text: str, start: int, end: int) -> str:
    """The number among a few words of its own line."""
    head = text[:start].rpartition("\n")[2]
    tail = text[end:].partition("\n")[0]
    if len(head) > 40:
        head = "…" + head[-40:].partition(" ")[2]
    if len(tail) > 25:
        tail = tail[:25].rpartition(" ")[0] + "…"
    return f"{head}{text[start:end]}{tail}".strip()


@lru_cache(maxsize=16)
def _check(note: str, source: str) -> tuple[str, ...]:
    text = unicodedata.normalize("NFC", note)
    folded = LIST_MARK.sub(lambda m: " " * len(m[0]), _fold(text))
    heard = SOFTWARE_MARK.sub(" . ", _fold(unicodedata.normalize("NFC", source)))
    said = _said(heard)
    names = set(re.findall(r"[a-z]+", heard))
    names |= {MONTHS[int(m) - 1] for m in SHORT_DATE.findall(heard) if 0 < int(m) <= 12}

    wrong: list[tuple[int, int]] = []
    dates: list[tuple[int, int]] = []
    for m in NUMERIC_DATE.finditer(folded):
        dates.append(m.span())
        day, month, year = (int(g) for g in m.groups())
        known = {n.value for n in said}
        named = 0 < month <= 12 and MONTHS[month - 1] in names
        if not (day in known and (named or month in known) and {year, year % 100} & known):
            wrong.append(m.span())
    for n in _read(_tokens(folded)):
        if any(start <= n.start < end for start, end in dates):
            continue
        if n.article or (n.value == 1 and n.unit is None) or folded[n.start : n.end] in GROUPS:
            continue
        if folded[n.start : n.end] in ("demi", "demie", "quart"):
            continue  # "demi-sœur": not a quantity
        if not any(_same(n, s) for s in said):
            wrong.append((n.start, n.end))
    for m in re.finditer(r"[a-z]+", folded):
        word = m[0]
        dated = word in MONTHS or word.removesuffix("s") in DAYS
        if dated and not {word, word.removesuffix("s"), f"{word}s"} & names:
            wrong.append(m.span())
    return tuple(dict.fromkeys(_excerpt(text, *span) for span in sorted(wrong)))


def unsupported(note: str, source: str) -> list[str]:
    """Excerpts of the note around each number, month or weekday absent from the source."""
    return list(_check(note, source))


def with_warning(note: str, source: str) -> str:
    """The note as it is mailed: untouched, the warning below a line."""
    doubts = warning(note, source)
    return f"{note}\n\n---\n{doubts}" if doubts else note


def warning(note: str, source: str) -> str:
    """The same, worded to be shown under the note; empty when there is nothing to check."""
    doubts = unsupported(note, source)
    return "\n".join([HEADING, *(f"- « {d} »" for d in doubts)]) if doubts else ""
