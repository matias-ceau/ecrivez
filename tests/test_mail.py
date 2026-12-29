from typing import cast

import pytest

from ecrivez import mail
from ecrivez.writer import ToolError

CONFIG = """
host = "smtp.example.org"
user = "moi@example.org"
password = "secret"
"""


class FakeServer:
    def __init__(self):
        self.logins, self.sent, self.where = [], [], None

    def __call__(self, host, port):
        self.where = (host, port)
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def login(self, user, password):
        self.logins.append((user, password))

    def send_message(self, message):
        self.sent.append(message)


def env_with(tmp_path, text=CONFIG, **extra):
    (tmp_path / "mail.toml").write_text(text, encoding="utf-8")
    return {"ECRIVEZ_DATA": str(tmp_path), **extra}


def post(env, note="n", **options):
    server = FakeServer()
    mail.send(note, env, connect=cast(mail.Connect, server), **options)
    return server


def test_note_is_sent_with_a_subject_free_of_patient_data(tmp_path):
    server = post(env_with(tmp_path), "Mme X, anorexie")
    (message,) = server.sent
    assert server.where == ("smtp.example.org", 465)
    assert server.logins == [("moi@example.org", "secret")]
    assert message.get_content().strip() == "Mme X, anorexie"
    assert message["Subject"].startswith("Note ecrivez 20") and "X" not in message["Subject"]


def test_the_default_recipient_is_the_account_then_to_then_the_environment(tmp_path):
    env = env_with(tmp_path)
    assert post(env).sent[0]["To"] == "moi@example.org"
    env = env_with(tmp_path, CONFIG + 'to = "perso@example.org"\n')
    assert mail.default_recipient(env) == "perso@example.org"
    env["ECRIVEZ_MAIL_TO"] = "ailleurs@example.org"
    assert post(env).sent[0]["To"] == "ailleurs@example.org"


def test_a_typed_address_wins_over_the_default(tmp_path):
    env = env_with(tmp_path, CONFIG + 'to = "perso@example.org"\n')
    assert post(env, to="hopital@example.org").sent[0]["To"] == "hopital@example.org"


def test_a_malformed_address_is_refused_before_connecting(tmp_path):
    with pytest.raises(ToolError, match="adresse invalide"):
        post(env_with(tmp_path), to="a@example.org,b@example.org")


def test_the_password_can_come_from_a_command(tmp_path):
    text = CONFIG.replace('password = "secret"', 'password_command = "pass show mail"')
    calls, server = [], FakeServer()
    run = lambda argv, stdin: calls.append(argv) or "s3\nautre\n"
    mail.send("n", env_with(tmp_path, text), run, connect=cast(mail.Connect, server))
    assert calls == [["pass", "show", "mail"]]
    assert server.logins == [("moi@example.org", "s3")]


def test_a_server_failure_is_reported(tmp_path):
    def down(host, port):
        raise TimeoutError("timed out")

    with pytest.raises(ToolError, match="timed out"):
        mail.send("n", env_with(tmp_path), connect=down)


def test_mail_is_unavailable_until_the_file_is_filled_in(tmp_path):
    env = {"ECRIVEZ_DATA": str(tmp_path)}
    assert mail.available(env) is False
    assert mail.available(env_with(tmp_path, "# host = 'x'\n")) is False
    with pytest.raises(ToolError, match="non configuré"):
        post(env)
    assert mail.available(env_with(tmp_path)) is True


def test_a_broken_file_is_offered_and_named(tmp_path):
    env = env_with(tmp_path, "host = \n")
    assert mail.available(env) is True
    with pytest.raises(ToolError, match="illisible"):
        post(env)


def test_addresses_offered_come_from_the_file_or_the_environment(tmp_path):
    env = env_with(tmp_path, CONFIG + 'choices = ["hopital@example.org", "pas une adresse"]\n')
    assert mail.choices(env) == ["hopital@example.org"]
    env["ECRIVEZ_MAIL_CHOICES"] = " b@example.org ,,"
    assert mail.choices(env) == ["b@example.org"]


def test_only_a_single_plain_address_is_valid():
    assert mail.valid("prenom.nom@chu-exemple.fr")
    for bad in ("-x@example.org", "a b@example.org", "a@b", "a@example.org,b@example.org", ""):
        assert not mail.valid(bad)
