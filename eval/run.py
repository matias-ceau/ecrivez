"""Measure ecrivez on fictional consultations: synthetic voices, real transcription and drafting.

uv run eval/run.py audio                      # synthesise the consultations (piper, offline)
uv run eval/run.py transcribe MODEL [...]     # paid calls; MODEL, MODEL@retention or local/SIZE
uv run eval/run.py draft MODEL [...]          # write a note from each transcript (claude -p)
uv run eval/run.py report                     # score everything already on disk
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tomllib
import wave
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from ecrivez import audio, writer
from ecrivez.desk import Desk, open_desk

HERE = Path(__file__).parent
WORK = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ecrivez-eval"
VOICES: dict[str, tuple[str, str | None]] = {
    "M": ("fr_FR-tom-medium", None),
    "P": ("fr_FR-siwis-medium", None),
    "T": ("fr_FR-upmc-medium", "0"),
}
RATE = 22050
PAUSE = 0.45
LEXICON = "craving, diazépam, thiamine, acamprosate, méthadone, clozapine, méthylphénidate"

Scenario = dict[str, Any]


def scenarios() -> dict[str, Scenario]:
    files = sorted((HERE / "scenarios").glob("*.toml"))
    return {f.stem: tomllib.loads(f.read_text(encoding="utf-8")) for f in files}


def turns(scenario: Scenario) -> list[tuple[str, str]]:
    pairs = (line.split(": ", 1) for line in scenario["turns"].strip().splitlines())
    return [(speaker, text) for speaker, text in pairs]


def slug(model: str) -> str:
    return re.sub(r"[^\w.-]+", "_", model)


def say(text: str, voice: str, speaker: str | None, dest: Path) -> None:
    argv = ["uvx", "--from", "piper-tts", "piper", "-m", voice, "-f", str(dest)]
    argv += ["--data-dir", str(WORK / "voices")]
    if speaker:
        argv += ["-s", speaker]
    subprocess.run(argv, input=text, text=True, check=True, capture_output=True)


def synthesise(name: str, scenario: Scenario) -> None:
    folder = WORK / "audio" / name
    folder.mkdir(parents=True, exist_ok=True)
    clean = folder / "clean.wav"
    with wave.open(str(clean), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", ""))
        for number, (who, text) in enumerate(turns(scenario)):
            part = folder / f"{number:02}.wav"
            say(text, *VOICES[who], part)
            argv = ["ffmpeg", "-loglevel", "error", "-i", str(part), "-ar", str(RATE)]
            raw = subprocess.run([*argv, "-f", "s16le", "-"], check=True, capture_output=True)
            out.writeframes(raw.stdout)
            out.writeframes(b"\0\0" * int(RATE * PAUSE))
            part.unlink()
    # A desk microphone in an office: some room noise, no low frequencies, uneven level.
    noise = "anoisesrc=color=pink:amplitude=0.02:seed=7"
    mix = "[0]highpass=f=120,lowpass=f=6000,volume=0.6[v];[v][1]amix=duration=first:normalize=0"
    argv = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(clean), "-f", "lavfi", "-i", noise]
    argv += ["-filter_complex", mix, "-ar", "16000", str(folder / "consultation.flac")]
    subprocess.run(argv, check=True)
    print(f"{name}: audio prêt", flush=True)


def transcript_path(model: str, name: str) -> Path:
    return WORK / "transcripts" / slug(model) / f"{name}.txt"


def transcribe(model: str, name: str) -> None:
    dest = transcript_path(model, name)
    if dest.exists():
        return
    env = {k: v for k, v in os.environ.items() if not k.startswith("ECRIVEZ_")}
    if model.startswith("local/"):
        env |= {"ECRIVEZ_TRANSCRIBER": "local", "ECRIVEZ_WHISPER_MODEL": model.split("/", 1)[1]}
    else:
        name_only, _, retention = model.partition("@")
        env |= {"ECRIVEZ_TRANSCRIBER": "online", "ECRIVEZ_AUDIO_MODEL": name_only}
        env |= {"ECRIVEZ_ALLOW_RETENTION": "1"} if retention == "retention" else {}
    text = audio.transcribe(WORK / "audio" / name / "consultation.flac", LEXICON, env)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text + "\n", encoding="utf-8")


def fictional_desk() -> Desk:
    """A desk with the shipped templates only: never the doctor's own examples."""
    return open_desk({"ECRIVEZ_DATA": str(WORK / "desk")})


def draft(model: str, name: str) -> None:
    source = transcript_path(model, name)
    dest = WORK / "notes" / slug(model) / f"{name}.txt"
    if dest.exists() or not source.exists():
        return
    template = scenarios()[name].get("template")
    note = writer.draft(fictional_desk(), source.read_text(encoding="utf-8"), template, env={})
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(note + "\n", encoding="utf-8")


def found(pattern: str, text: str) -> bool:
    return (
        re.search(pattern, text.replace("\u202f", " ").replace("\xa0", " "), re.IGNORECASE)
        is not None
    )


def stated(pattern: str, text: str) -> bool:
    """Present, and not denied earlier in the same sentence ("pas de prise de laxatifs")."""
    for match in re.finditer(pattern, text, re.IGNORECASE):
        before = re.split(r"[.\n]", text[: match.start()])[-1]
        if not re.search(r"\b(pas|absence|aucune?|sans|jamais|ni)\b", before, re.IGNORECASE):
            return True
    return False


def words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.lower())


def word_error_rate(expected: str, heard: str) -> float:
    a, b = words(expected), words(heard)
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        previous, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (x != y))
    return row[-1] / len(a)


def missing(scenario: Scenario, text: str, note: bool) -> list[str]:
    key = "note" if note else "pattern"
    return [f["id"] for f in scenario["facts"] if not found(f.get(key) or f["pattern"], text)]


def report() -> None:
    every = scenarios()
    for stage in ("transcripts", "notes"):
        for folder in sorted((WORK / stage).glob("*")):
            hit = total = 0
            wers: list[float] = []
            problems: list[str] = []
            for name, scenario in every.items():
                path = folder / f"{name}.txt"
                if not path.exists():
                    problems.append(f"{name} : absent")
                    continue
                text = path.read_text(encoding="utf-8")
                lost = missing(scenario, text, stage == "notes")
                total += len(scenario["facts"])
                hit += len(scenario["facts"]) - len(lost)
                problems += [f"{name} : manque « {f} »" for f in lost]
                if stage == "notes":
                    wrong = [f["id"] for f in scenario["forbidden"] if stated(f["pattern"], text)]
                    problems += [f"{name} : INTERDIT « {f} »" for f in wrong]
                else:
                    spoken = " ".join(t for _, t in turns(scenario))
                    heard = audio.TURN_LABEL.sub("", text)
                    wers.append(word_error_rate(spoken, heard))
            rate = f", mots faux {100 * sum(wers) / len(wers):.1f} %" if wers else ""
            print(f"\n## {stage} {folder.name} : faits {hit}/{total}{rate}")
            print("\n".join(f"- {p}" for p in problems))


def each(models: list[str], step: Callable[[str, str], None]) -> None:
    jobs = [(m, n) for m in models for n in scenarios()]

    def safe(job: tuple[str, str]) -> None:
        try:
            step(*job)
            print(*job, "ok", flush=True)
        except writer.ToolError as e:
            print(*job, "ÉCHEC", e, flush=True)

    # One Whisper fills several GB: never run two at once.
    alone = any(m.startswith("local/") for m in models)
    with ThreadPoolExecutor(1 if alone else 3) as pool:
        list(pool.map(safe, jobs))


def main(argv: list[str]) -> int:
    match argv:
        case ["audio"]:
            (WORK / "voices").mkdir(parents=True, exist_ok=True)
            for name, scenario in scenarios().items():
                synthesise(name, scenario)
        case ["transcribe", *models] if models:
            each(models, transcribe)
        case ["draft", *models] if models:
            each(models, draft)
        case ["report"]:
            report()
        case _:
            print(__doc__)
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
