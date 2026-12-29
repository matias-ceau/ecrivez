"""Documents joined to a session (letters, lab results), used when drafting the note."""

from __future__ import annotations

import base64
import os
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path

from ecrivez import audio
from ecrivez.writer import DOCUMENTS_HEADING, Post, Run, ToolError, run_tool

FOLDER = "documents"
PENDING = "prochaine"  # in the data folder: joined before the recording starts
IMAGES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
TEXTS = {".txt", ".md"}
ONLINE = "lecture du document"
DEFAULT_MODEL = "anthropic/claude-sonnet-5.6"
MAX_TOKENS = 16_384
PROMPT = (
    "Transcris intégralement le texte de cette page d'un document médical, sans résumer, "
    "corriger ni commenter. Garde l'ordre de lecture ; rends les tableaux ligne par ligne, "
    "chaque valeur avec son intitulé et son unité. Un passage illisible est noté [illisible]. "
    "Si la page ne porte aucun texte, réponds exactement : [page vide]"
)
EMPTY = "[page vide]"


def _read_page(image: Path, mime: str, env: Mapping[str, str], post: Post) -> str:
    """One page seen by a model. No OpenRouter PDF plugin: they ignore zero data retention."""
    try:
        base, key = audio._account(env)
    except KeyError:
        raise ToolError(ONLINE, "variable OPENROUTER_API_KEY absente") from None
    data = base64.b64encode(image.read_bytes()).decode()
    content = [
        {"type": "text", "text": PROMPT},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}},
    ]
    payload = {
        "model": env.get("ECRIVEZ_DOCUMENT_MODEL") or DEFAULT_MODEL,
        "max_tokens": MAX_TOKENS,
        "messages": [{"role": "user", "content": content}],
        **audio.routing(base, env, []),
    }
    try:
        answer = post(f"{base}/chat/completions", key, payload)
    except ToolError as e:
        raise ToolError(ONLINE, e.detail) from None
    if "error" in answer or not answer.get("choices"):
        detail = (answer.get("error") or {}).get("message") or "réponse vide"
        raise ToolError(ONLINE, str(detail))
    if answer["choices"][0].get("finish_reason") == "length":
        raise ToolError(ONLINE, "page coupée avant la fin")
    text = (answer["choices"][0]["message"].get("content") or "").strip()
    if not text:
        raise ToolError(ONLINE, "réponse vide")
    return "" if text == EMPTY else text


def _pdf(path: Path, env: Mapping[str, str], run: Run, post: Post) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        run(["pdftoppm", "-r", "150", "-png", str(path), f"{tmp}/page"], None)
        pages = sorted(Path(tmp).glob("page*.png"))  # pdftoppm pads the numbers
        return "\n\n".join(_read_page(page, "image/png", env, post) for page in pages).strip()


def extract(
    path: Path,
    env: Mapping[str, str] = os.environ,
    run: Run = run_tool,
    post: Post = audio.post_json,
) -> str:
    kind = path.suffix.lower()
    if kind == ".pdf":
        text = _pdf(path, env, run, post)
    elif kind in IMAGES:
        text = _read_page(path, IMAGES[kind], env, post)
    elif kind in TEXTS:
        try:
            text = path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as e:
            raise ToolError("document", f"{path.name} illisible ({e})") from None
    else:
        raise ToolError("document", f"{path.name} : format non pris en charge (PDF, image, texte)")
    if not text:
        raise ToolError("document", f"aucun texte lisible dans {path.name}")
    return text


def add(folder: Path, original: Path, text: str) -> str:
    """Keep a copy of the document and its text in the session; returns the name used."""
    target = folder / FOLDER
    target.mkdir(parents=True, exist_ok=True)
    name, n = original.name, 1
    while (target / f"{name}.extrait").exists():
        n += 1
        name = f"{original.stem}-{n}{original.suffix}"
    shutil.copyfile(original, target / name)
    (target / f"{name}.extrait").write_text(text + "\n", encoding="utf-8")
    return name


def names(folder: Path) -> list[str]:
    return [p.stem for p in sorted((folder / FOLDER).glob("*.extrait"))]


def remove_all(folder: Path) -> None:
    """Only the session's copies: the originals are never touched."""
    if (folder / FOLDER).exists():
        shutil.rmtree(folder / FOLDER)


def move(source: Path, session: Path) -> None:
    """Hand the waiting documents to a session that has none yet."""
    if (source / FOLDER).exists() and not (session / FOLDER).exists():
        shutil.move(source / FOLDER, session / FOLDER)


def with_documents(source: str, folder: Path) -> str:
    """The source to draft from: what was said, then every joined document."""
    blocks = [
        f"--- {p.stem} ---\n{p.read_text(encoding='utf-8').strip()}"
        for p in sorted((folder / FOLDER).glob("*.extrait"))
    ]
    if not blocks:
        return source
    return "\n\n".join([source, DOCUMENTS_HEADING, *blocks]).strip()
