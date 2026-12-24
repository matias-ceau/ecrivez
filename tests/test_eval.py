"""The scoring rules of eval/run.py, without audio, network or model."""

import importlib.util
import re
from pathlib import Path

import pytest

PATH = Path(__file__).parents[1] / "eval" / "run.py"
SPEC = importlib.util.spec_from_file_location("eval_run", PATH)
assert SPEC and SPEC.loader
run = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(run)


@pytest.mark.parametrize("name", list(run.scenarios()))
def test_the_spoken_text_holds_every_fact_and_patterns_compile(name):
    scenario = run.scenarios()[name]
    assert {who for who, _ in run.turns(scenario)} <= set(run.VOICES)
    assert run.missing(scenario, scenario["turns"], note=False) == []
    for rule in scenario["facts"] + scenario["forbidden"]:
        re.compile(rule.get("note") or rule["pattern"])


def test_a_denied_statement_is_not_a_forbidden_one():
    pattern = "prise de laxatifs"
    assert run.stated(pattern, "Vomissements arrêtés. Prise de laxatifs.")
    assert not run.stated(pattern, "Pas de prise de laxatifs.")
    assert run.stated(pattern, "Pas de prise de laxatifs. Reprise de poids. Prise de laxatifs.")


def test_word_error_rate_ignores_case_and_punctuation():
    assert run.word_error_rate("Oui, je dors bien.", "oui je dors bien") == 0
    assert run.word_error_rate("un deux trois quatre", "un deux quatre") == 0.25
