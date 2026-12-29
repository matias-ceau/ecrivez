"""Send the note over SMTP, with the account described in mail.toml in the data folder."""

from __future__ import annotations

import os
import re
import shlex
import smtplib
import ssl
import tomllib
from collections.abc import Callable, Mapping
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from ecrivez.desk import data_root
from ecrivez.writer import Run, ToolError, run_tool

CONFIG = "mail.toml"
TIMEOUT = 30
# Loose on purpose: one address, no list, no display name.
ADDRESS = re.compile(r"""[^\s@,;<>"'-][^\s@,;<>"']*@[^\s@,;<>"'.]+(\.[^\s@,;<>"'.]+)+""")

Connect = Callable[[str, int], smtplib.SMTP]


def valid(address: str) -> bool:
    return len(address) <= 254 and ADDRESS.fullmatch(address) is not None


def config_path(env: Mapping[str, str] = os.environ) -> Path:
    return data_root(env) / CONFIG


def _settings(env: Mapping[str, str]) -> dict[str, Any]:
    """Empty until the user fills the file in: it is seeded with comments only."""
    try:
        return tomllib.loads(config_path(env).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ToolError("mail", f"{config_path(env)} illisible ({e})") from None


def available(env: Mapping[str, str] = os.environ) -> bool:
    try:
        return bool(_settings(env))
    except ToolError:
        return True  # offered anyway, so that sending says what is wrong with the file


def default_recipient(env: Mapping[str, str] = os.environ) -> str:
    """Where a note goes when no address is chosen: `to`, else the account itself."""
    try:
        settings = _settings(env)
    except ToolError:
        settings = {}
    return str(env.get("ECRIVEZ_MAIL_TO") or settings.get("to") or settings.get("user") or "")


def choices(env: Mapping[str, str] = os.environ) -> list[str]:
    """Addresses offered besides the usual one."""
    try:
        listed = _settings(env).get("choices", [])
    except ToolError:
        listed = []
    if from_env := env.get("ECRIVEZ_MAIL_CHOICES"):
        listed = from_env.split(",")
    stripped = (str(a).strip() for a in listed)
    return [a for a in stripped if valid(a)]


def _password(settings: Mapping[str, Any], run: Run) -> str:
    if password := settings.get("password"):
        return str(password)
    command = settings.get("password_command")
    if command and (lines := run(shlex.split(str(command)), None).splitlines()):
        return lines[0]
    raise ToolError("mail", "ni password ni password_command ne donne de mot de passe")


def _connect(host: str, port: int) -> smtplib.SMTP:
    context = ssl.create_default_context()
    if port == 587:
        server = smtplib.SMTP(host, port, timeout=TIMEOUT)
        server.starttls(context=context)
        return server
    return smtplib.SMTP_SSL(host, port, timeout=TIMEOUT, context=context)


def send(
    note: str,
    env: Mapping[str, str] = os.environ,
    run: Run = run_tool,
    to: str | None = None,
    connect: Connect = _connect,
) -> None:
    """The subject carries only the date: nothing about the patient outside the body."""
    settings = _settings(env)
    host, user = settings.get("host"), settings.get("user")
    if not host or not user:
        raise ToolError("mail", f"compte non configuré, remplir {config_path(env)}")
    target = to or default_recipient(env)
    if not valid(target):
        raise ToolError("mail", f"adresse invalide : {target}")

    message = EmailMessage()
    message["From"] = str(user)
    message["To"] = target
    message["Subject"] = f"Note ecrivez {datetime.now():%Y-%m-%d %H:%M}"
    message.set_content(note)
    password = _password(settings, run)
    try:
        with connect(str(host), int(settings.get("port", 465))) as server:
            server.login(str(user), password)
            server.send_message(message)
    except (OSError, ValueError) as e:  # smtplib's errors are OSErrors
        raise ToolError("mail", str(e)) from None
