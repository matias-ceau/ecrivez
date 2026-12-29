from pathlib import Path

import pytest

from ecrivez import documents, writer
from ecrivez.desk import open_desk
from ecrivez.writer import ToolError


def test_joined_documents_follow_what_was_said(tmp_path):
    letter = tmp_path / "courrier.txt"
    letter.write_text("Sertraline 50 mg", encoding="utf-8")
    session = tmp_path / "seance"
    session.mkdir()
    assert documents.with_documents("dit", session) == "dit"
    documents.add(session, letter, documents.extract(letter))
    assert documents.add(session, letter, "bis") == "courrier-2.txt"
    source = documents.with_documents("dit", session)
    assert source.index("dit") < source.index(writer.DOCUMENTS_HEADING) < source.index("Sertraline")
    documents.remove_all(session)
    assert documents.names(session) == [] and letter.exists()


def test_each_pdf_page_is_read_online_without_retention(tmp_path):
    payloads = []

    def run(argv, stdin):
        for number in (1, 2):
            Path(f"{argv[-1]}-{number}.png").write_bytes(b"png")
        return ""

    def post(url, key, payload):
        payloads.append(payload)
        return {"choices": [{"message": {"content": f"page {len(payloads)}"}}]}

    env = {"OPENROUTER_API_KEY": "k"}
    assert documents.extract(tmp_path / "a.pdf", env, run, post) == "page 1\n\npage 2"
    assert all(p["provider"] == {"zdr": True, "data_collection": "deny"} for p in payloads)
    assert all("plugins" not in p for p in payloads)


def test_a_page_cut_short_or_unanswered_is_an_error(tmp_path):
    image = tmp_path / "a.png"
    image.write_bytes(b"png")
    cut = {"choices": [{"message": {"content": "début"}, "finish_reason": "length"}]}
    for answer in (cut, {"error": {"message": "no endpoint"}}):
        with pytest.raises(ToolError, match="lecture du document"):
            documents.extract(image, {"OPENROUTER_API_KEY": "k"}, post=lambda *a, sent=answer: sent)
    with pytest.raises(ToolError, match="OPENROUTER_API_KEY"):
        documents.extract(image, {})


def test_a_document_without_text_is_refused(tmp_path):
    empty = tmp_path / "vide.txt"
    empty.write_text("  ", encoding="utf-8")
    with pytest.raises(ToolError, match="aucun texte"):
        documents.extract(empty)
    with pytest.raises(ToolError, match="format"):
        documents.extract(tmp_path / "a.docx")


def test_the_writer_is_told_how_to_use_documents_only_when_there_are_some(tmp_path):
    desk = open_desk({"ECRIVEZ_DATA": str(tmp_path)})
    systems = []

    def run(argv, stdin):
        systems.append(argv[-1])
        return "note"

    writer.draft(desk, "dit", "premiere-tca", run, {})
    writer.draft(desk, f"dit\n\n{writer.DOCUMENTS_HEADING}\nx", "premiere-tca", run, {})
    assert "se contredisent" not in systems[0] and "se contredisent" in systems[1]


def test_waiting_documents_survive_a_restart_and_go_to_one_session_only(tmp_path):
    letter = tmp_path / "courrier.txt"
    letter.write_text("x", encoding="utf-8")
    pending, first, second = tmp_path / documents.PENDING, tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    documents.add(pending, letter, "x")
    assert documents.names(pending) == ["courrier.txt"]
    documents.move(pending, first)
    documents.move(pending, second)
    assert documents.names(first) == ["courrier.txt"]
    assert documents.names(pending) == documents.names(second) == []
