import pytest


@pytest.fixture(autouse=True)
def no_online_drafting_from_the_real_environment(monkeypatch):
    monkeypatch.delenv("ECRIVEZ_DRAFT_MODEL", raising=False)
    monkeypatch.delenv("ECRIVEZ_FALLBACK", raising=False)


@pytest.fixture(autouse=True)
def own_whisper_lock(monkeypatch, tmp_path_factory):
    """A real Whisper running on this machine must not block the tests."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path_factory.mktemp("runtime")))
