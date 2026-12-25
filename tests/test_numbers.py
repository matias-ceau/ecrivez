"""Numbers of the note that the transcript does not hold are pointed out, never changed."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from ecrivez import numbers

DATA = Path(__file__).parent / "data" / "eval"
NOTES = sorted(DATA.glob("*/*.note.txt"))
DOSE = re.compile(r"\b(\d+(?:,\d+)?) (mg|g|kg)\b")

# Not a false alarm: Whisper heard "de comprimer", the model guessed "2 comprimés".
# A guessed number, even a right one, must be read again by the doctor.
GUESSED = {
    "local_large-v3-turbo/sevrage-alcool.note.txt": [
        "- Acamprosate : introduction à 2 comprimés matin, midi…"
    ],
}


def pair(path: Path) -> tuple[str, str]:
    source = path.with_name(path.name.replace(".note.", ".source."))
    return path.read_text(encoding="utf-8"), source.read_text(encoding="utf-8")


def test_the_twelve_notes_of_the_evaluation_are_all_there():
    assert len(NOTES) == 12


@pytest.mark.parametrize("path", NOTES, ids=lambda p: f"{p.parent.name}-{p.name.split('.')[0]}")
def test_no_false_alarm_on_the_notes_of_the_evaluation(path):
    assert numbers.unsupported(*pair(path)) == GUESSED.get(f"{path.parent.name}/{path.name}", [])


@pytest.mark.parametrize("path", NOTES, ids=lambda p: f"{p.parent.name}-{p.name.split('.')[0]}")
def test_every_dose_changed_on_purpose_is_pointed_out(path):
    note, source = pair(path)
    for match in DOSE.finditer(note):
        for wrong in ("35", "750", "0,7"):  # none of them is in any transcript
            changed = note[: match.start(1)] + wrong + note[match.end(1) :]
            doubts = numbers.unsupported(changed, source)
            assert any(f"{wrong} {match[2]}" in doubt for doubt in doubts), changed


@pytest.mark.parametrize(
    ("note", "source"),
    [
        ("PA 138/84", "la tension est à cent trente-huit sur quatre-vingt-quatre"),
        ("1200 mg", "mille deux cents milligrammes"),
        ("1 200 mg", "1200 mg"),
        ("1200 mg", "1 200 mg"),
        ("1,2 g", "mille deux cents milligrammes"),
        ("0,5 g", "un demi-gramme"),
        ("1,5 g par jour", "un gramme et demi par jour"),
        ("52,4 kg pour 1,65 m", "cinquante-deux kilos quatre pour un mètre soixante-cinq"),
        ("52,4 kg pour 1,65 m", "52,4 kg, 1m65"),
        ("kaliémie à 3,4", "le potassium à trois virgule quatre"),
        ("INR 2,05", "deux virgule zéro cinq"),
        ("le 3114", "vous appelez le 31-14"),
        ("le 3114", "le trente et un quatorze"),
        ("arrêt en 2023", "en deux mille vingt-trois"),
        ("en 1998", "en mille neuf cent quatre-vingt-dix-huit"),
        ("71 ans et 97 kg", "soixante et onze ans, quatre-vingt-dix-sept kilos"),
        ("craving 6/10", "je dirais six sur dix"),
        ("2e épisode", "le deuxième épisode"),
        ("dans 15 jours", "dans une quinzaine de jours"),
        ("dans 15 jours", "dans deux semaines"),
        ("30 minutes de marche", "une demi-heure de marche"),
        ("coucher à 0 h, lever à 12 h", "je me couche à minuit et me lève à midi"),
        ("trois fois par jour", "matin, midi et soir"),
        ("le 12/11/2026", "le douze novembre 2026"),
        ("en août", "au mois d'AOÛT"),
        ("Un épisode, une seule fois", "c'est arrivé"),
        ("1. Motif\n2) Examen", "rien"),
        ("paliers de 5 mg", "cinq par cinq"),
    ],
)
def test_the_same_number_said_otherwise_is_not_an_alarm(note, source):
    assert numbers.unsupported(note, source) == []


@pytest.mark.parametrize(
    ("note", "source", "excerpt"),
    [
        ("Diazépam 100 mg le soir", "diazépam dix milligrammes le soir", "100 mg"),
        ("Diazépam 5 mg", "diazépam dix milligrammes depuis cinq semaines", "5 mg"),
        ("Clozapine 225 g", "clozapine 225 mg", "225 g"),
        ("Revu le 3 janvier", "on se revoit le 3 décembre", "janvier"),
        ("Rendez-vous jeudi", "à mardi", "jeudi"),
        ("PA 128/84", "138 sur 84", "128"),
        ("quatre crises par semaine", "trois crises par semaine", "quatre"),
        ("Arrêt en 2022", "en deux mille vingt-trois", "2022"),
        ("1 mg de lorazépam", "un peu de lorazépam", "1 mg"),
        ("voir la tranche 2", "bonjour\n[tranche 2 inaudible]", "2"),
        ("le 12/10/2026", "le douze novembre 2026", "12/10/2026"),
    ],
)
def test_a_number_the_source_does_not_hold_is_pointed_out(note, source, excerpt):
    (doubt,) = numbers.unsupported(note, source)
    assert excerpt in doubt


def test_the_warning_quotes_the_note_and_is_empty_when_all_is_well():
    assert numbers.warning("Diazépam 10 mg", "diazépam 10 mg") == ""
    shown = numbers.warning("Traitement : diazépam 100 mg le soir.", "diazépam 10 mg")
    assert shown.startswith(numbers.HEADING) and "diazépam 100 mg le soir" in shown
