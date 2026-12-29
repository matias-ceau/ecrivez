"""ECRIVEZ_FALLBACK=local: a consultation gives a note even when the online account is empty."""

from __future__ import annotations

import os
import threading
import time
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from ecrivez import audio, live, web, writer
from ecrivez.cli import Deps, main
from ecrivez.desk import open_desk
from ecrivez.writer import ToolError

NO_CREDIT = {"error": {"code": 402, "message": "Insufficient credits"}}
KEY = {"OPENROUTER_API_KEY": "sk"}
RESCUED = {**KEY, "ECRIVEZ_FALLBACK": "local"}


def answer(text: str) -> dict[str, Any]:
    return {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}


class Account:
    """The online service: gives the scripted answers, then the last one forever."""

    def __init__(self, *answers: dict[str, Any] | Exception) -> None:
        self.answers = list(answers)
        self.calls = 0
        self.prompts: list[str] = []

    def __call__(self, url: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls += 1
        self.prompts.append(payload["messages"][0]["content"][0]["text"])
        given = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(given, Exception):
            raise given
        return given


class Tools:
    """ffmpeg, whisper and claude, as `run`."""

    def __init__(self, heard: str | None = "Sertraline cinquante milligrammes.") -> None:
        self.heard = heard
        self.whispers = 0
        self.sources: list[str] = []
        self.parts = 1

    def __call__(self, argv: list[str], stdin: str | None = None) -> str:
        if argv[0] == "whisper":
            self.whispers += 1
            out = Path(argv[argv.index("--output_dir") + 1])
            if self.heard is not None:
                (out / f"{Path(argv[1]).stem}.txt").write_text(self.heard, encoding="utf-8")
        elif argv[0] == "claude":
            self.sources.append(stdin or "")
            return "NOTE COMPLÈTE"
        elif "%03d" in argv[-1]:
            for n in range(self.parts):
                Path(argv[-1].replace("%03d", f"{n:03d}")).write_bytes(b"x")
        else:
            Path(argv[-1]).write_bytes(b"x")
        return ""


# -- the phone page, from audio to note ------------------------------------------------


def studio_of(tmp_path: Path, env: dict[str, str], account: Account, tools: Tools) -> web.Studio:
    return web.Studio(
        open_desk({"ECRIVEZ_DATA": str(tmp_path)}),
        lambda: live.part_transcriber("", env, tools, account),
        run=tools,
        draft=lambda desk, source, template: writer.draft(desk, source, template, tools, env),
        send=lambda note, *, to=None: None,
        can_mail=lambda: False,
        addresses=list,
        default_address=str,
        auto=True,
        retry=0,
        poll=0.01,
    )


def consultation(studio: web.Studio, parts: int = 3) -> str:
    sid = studio.create()
    for tranche in range(parts):
        studio.chunk(sid, tranche, 0, b"audio")
    studio.finish(sid)
    return sid


def wait_for(condition: Any, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "rien ne s'est passé à temps"
        time.sleep(0.01)


def test_no_credit_left_still_gives_a_complete_note(tmp_path):
    account, tools = Account(NO_CREDIT), Tools()
    studio = studio_of(tmp_path, RESCUED, account, tools)
    sid = consultation(studio)
    wait_for(lambda: studio.state(sid)["note"])
    state = studio.state(sid)
    assert state["note"] == "NOTE COMPLÈTE"
    assert state["transcription"].count("Sertraline cinquante milligrammes.") == 3
    assert tools.sources == [state["transcription"]]
    assert tools.whispers == 3
    assert "secours local" in state["mode"] and "3 tranches sur 3" in state["mode"]
    studio.shutdown()


def test_without_the_setting_nothing_changes(tmp_path):
    account, tools = Account(NO_CREDIT), Tools()
    studio = studio_of(tmp_path, KEY, account, tools)
    sid = consultation(studio)
    wait_for(lambda: account.calls > 10)  # retried for as long as it takes, as before
    state = studio.state(sid)
    assert tools.whispers == 0
    assert state["note"] is None and state["transcription"] == ""
    assert "Insufficient credits" in state["panne"]
    assert state["mode"] == "" and state["secours"] is False
    studio.shutdown()


def test_the_page_tells_the_mode_even_after_the_session_is_assembled(tmp_path):
    studio = studio_of(tmp_path, RESCUED, Account(answer("[00:00] A : bonjour")), Tools())
    sid = consultation(studio)
    wait_for(lambda: studio.state(sid)["note"])
    assert studio.state(sid)["mode"] == "en ligne"
    studio.shutdown()
    page = (Path(web.__file__).parent / "resources" / "web" / "index.html").read_text("utf-8")
    assert "s.mode" in page and "s.secours" in page


def test_the_page_says_when_the_rescue_is_running(tmp_path):
    started, go = threading.Event(), threading.Event()
    tools = Tools()

    def slow(argv: list[str], stdin: str | None = None) -> str:
        if argv[0] == "whisper":
            started.set()
            go.wait(5)
        return tools(argv, stdin)

    studio = studio_of(tmp_path, RESCUED, Account(NO_CREDIT), tools)
    studio.transcriber = lambda: live.part_transcriber("", RESCUED, slow, Account(NO_CREDIT))
    sid = consultation(studio, 1)
    assert started.wait(5)
    assert studio.state(sid)["secours"] is True
    go.set()
    wait_for(lambda: studio.state(sid)["note"])
    assert studio.state(sid)["secours"] is False
    studio.shutdown()


# -- when to fall back -----------------------------------------------------------------


def attempts(transcribe: live.TranscribePart, part: Path, n: int) -> list[str]:
    got = []
    for _ in range(n):
        try:
            got.append(transcribe(part, "")[0] or "")
        except ToolError:
            got.append("échec")
    return got


def test_one_or_two_failures_are_not_enough(tmp_path):
    account = Account(NO_CREDIT, ToolError(audio.ONLINE, "injoignable"), answer("A : en ligne"))
    tools = Tools("local")
    transcribe = live.part_transcriber("", RESCUED, tools, account)
    assert attempts(transcribe, tmp_path / "p.flac", 3) == ["échec", "échec", "A : en ligne"]
    assert tools.whispers == 0


def test_once_down_each_part_tries_online_once_and_comes_back_when_it_can(tmp_path):
    account = Account(NO_CREDIT, NO_CREDIT, NO_CREDIT, NO_CREDIT, answer("A : en ligne"), NO_CREDIT)
    transcribe = live.part_transcriber("", RESCUED, Tools("local"), account)
    got = attempts(transcribe, tmp_path / "p.flac", 6)
    assert got == ["échec", "échec", "local", "local", "A : en ligne", "échec"]


def test_a_rescue_that_fails_gives_both_reasons_and_no_text(tmp_path):
    # openai-whisper prints "Skipping…" and exits with 0 when it fails: only the file tells.
    transcribe = live.part_transcriber("", RESCUED, Tools(None), Account(NO_CREDIT))
    attempts(transcribe, tmp_path / "p.flac", 2)
    with pytest.raises(ToolError) as e:
        transcribe(tmp_path / "p.flac", "")
    assert "whisper" in str(e.value) and "Insufficient credits" in str(e.value)


def test_a_rescued_part_does_not_make_the_next_one_forget_the_voices(tmp_path):
    session = live.Session(tmp_path)
    session.parts_dir.mkdir()
    parts = [session.parts_dir / f"part{n:03d}.flac" for n in range(3)]
    for part in parts:
        part.write_bytes(b"x")
    online = answer("[00:00] A : bonjour")
    account = Account(online, NO_CREDIT, NO_CREDIT, NO_CREDIT, online)
    worker = live.Worker(
        session, live.part_transcriber("", RESCUED, Tools("sans voix"), account),
        lambda m: None, threading.Event(), run=Tools(), retry=0, poll=0,
    )  # fmt: skip
    worker.run()
    assert session.transcript() == "A : bonjour\nsans voix\nA : bonjour"
    assert "A : bonjour" in account.prompts[-1]
    assert "1 tranche sur 3" in session.mode()


def test_an_unknown_value_is_refused_before_any_paid_call(tmp_path):
    account = Account(NO_CREDIT)
    transcribe = live.part_transcriber("", {**KEY, "ECRIVEZ_FALLBACK": "oui"}, Tools(), account)
    with pytest.raises(ToolError, match="ECRIVEZ_FALLBACK=oui"):
        transcribe(tmp_path / "p.flac", "")
    assert account.calls == 0


def test_only_one_whisper_runs_at_a_time(tmp_path):
    running, most, guard = 0, 0, threading.Lock()
    tools = Tools("local")

    def run(argv: list[str], stdin: str | None = None) -> str:
        nonlocal running, most
        if argv[0] != "whisper":
            return tools(argv, stdin)
        with guard:
            running += 1
            most = max(most, running)
        time.sleep(0.03)
        try:
            return tools(argv, stdin)
        finally:
            with guard:
                running -= 1

    def session(n: int) -> None:
        transcribe = live.part_transcriber("", RESCUED, run, Account(NO_CREDIT))
        attempts(transcribe, tmp_path / f"{n}.flac", 3)

    threads = [threading.Thread(target=session, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert tools.whispers == 4 and most == 1


def test_the_whisper_lock_never_follows_a_link(tmp_path, monkeypatch):
    precious = tmp_path / "precious"
    precious.write_text("contenu")
    (tmp_path / f"ecrivez-whisper-{os.getuid()}.lock").symlink_to(precious)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    with pytest.raises(ToolError, match="verrou"):
        audio.transcribe_local(tmp_path / "p.mp3", "", {}, Tools())
    assert precious.read_text() == "contenu"


# -- the terminal ------------------------------------------------------------------------


def terminal(tmp_path: Path, env: dict[str, str], account: Account, tools: Tools, monkeypatch):
    monkeypatch.setattr(audio, "FALLBACK_PAUSE", 0)
    monkeypatch.setattr(audio, "transcribe", partial(audio.transcribe, post=account))
    out: list[str] = []
    sound = tmp_path / "consultation.mp3"
    sound.write_bytes(b"x")
    deps = Deps(
        env={**env, "ECRIVEZ_DATA": str(tmp_path / "data")}, run=tools,
        copy=lambda text: None, out=out.append, err=out.append,
    )  # fmt: skip
    return main(["fichier", str(sound)], deps), "\n".join(out)


def test_the_terminal_falls_back_too_and_says_so(tmp_path, monkeypatch):
    account, tools = Account(NO_CREDIT), Tools()
    tools.parts = 2
    code, shown = terminal(tmp_path, RESCUED, account, tools, monkeypatch)
    assert code == 0 and "NOTE COMPLÈTE" in shown
    assert tools.whispers == 2 and account.calls == 4  # three tries, then one for the next part
    assert "Insufficient credits" in shown and "secours local" in shown


def test_the_terminal_without_the_setting_fails_at_once_as_before(tmp_path, monkeypatch):
    account, tools = Account(NO_CREDIT), Tools()
    code, shown = terminal(tmp_path, KEY, account, tools, monkeypatch)
    assert code == 2 and account.calls == 1 and tools.whispers == 0
    assert "L'audio est conservé" in shown
