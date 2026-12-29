"""A small window: record a consultation, watch it transcribe, draft the note."""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
import tkinter as tk
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from ecrivez import audio, documents, live, mail, numbers, writer
from ecrivez.cli import _current_template, copy_to_clipboard
from ecrivez.desk import Desk, open_desk
from ecrivez.writer import ToolError

FREE = "libre"
RED = "#D14D41"
BG = "#100F0F"
FIELD = "#282726"
FG = "#CECDC3"
ACCENT = "#4385BE"


@dataclass
class Slot:
    """Documents of one consultation, possibly read before its recording starts."""

    folder: Path | None = None
    waiting: list[tuple[Path, str]] = field(default_factory=list)
    reading: int = 0

    def add(self, original: Path, text: str) -> None:
        if self.folder:
            documents.add(self.folder, original, text)
        else:
            self.waiting.append((original, text))

    def bind(self, folder: Path) -> None:
        self.folder = folder
        for original, text in self.waiting:
            documents.add(folder, original, text)
        self.waiting.clear()

    def names(self) -> list[str]:
        return documents.names(self.folder) if self.folder else [p.name for p, _ in self.waiting]


class App:
    def __init__(self, root: tk.Tk, desk: Desk, env: Mapping[str, str] = os.environ) -> None:
        self.root = root
        self.desk = desk
        self.env = env
        self.events: queue.Queue[tuple[object, str, str]] = queue.Queue()
        self.session: live.Session | None = None
        self.recorder: live.Recorder | None = None
        self.recording = threading.Event()
        self.workers: list[live.Worker] = []
        self.started = 0.0
        self.drafting = False
        self.source = ""  # what the note on screen was drafted from
        self.slot = Slot()  # documents of the consultation on screen
        self.upcoming = Slot()  # documents for the next recording
        self.read: queue.Queue[tuple[Slot, Path, str, str]] = queue.Queue()

        root.title("Ecrivez")
        root.geometry("760x680")
        root.protocol("WM_DELETE_WINDOW", self.close)

        top = ttk.Frame(root, padding=10)
        top.pack(fill="x")
        self.button = tk.Button(
            top, text="●  Enregistrer", font=("Sans", 16, "bold"), fg=RED, width=14,
            command=self.toggle, relief="flat", background=FIELD, borderwidth=0, pady=6,
            highlightthickness=0,
        )  # fmt: skip
        self.button.pack(side="left")
        self.clock = ttk.Label(top, text="00:00", font=("Sans", 20))
        self.clock.pack(side="left", padx=16)
        ttk.Label(top, text="Trame :").pack(side="left", padx=(16, 4))
        names = [*desk.templates(), FREE]
        self.template = tk.StringVar(value=_current_template(desk) or FREE)
        ttk.Combobox(
            top, textvariable=self.template, values=names, state="readonly", width=10
        ).pack(side="left")

        self.status = ttk.Label(root, text="Prêt.", padding=(10, 0), wraplength=720)
        self.status.pack(fill="x")

        docs_row = ttk.Frame(root, padding=(10, 4))
        bottom = ttk.Frame(root, padding=10)
        bottom.pack(side="bottom", fill="x")  # packed first: never squeezed out
        self.draft_button = ttk.Button(bottom, text="Rédiger la note", command=self.draft)
        self.draft_button.pack(side="left")
        ttk.Button(bottom, text="Copier la note", command=self.copy).pack(side="left", padx=6)
        self.mail_button = ttk.Button(bottom, text="Envoyer par mail", command=self.send_mail)
        self.mail_button.pack(side="left")
        ttk.Button(bottom, text="Ouvrir le dossier", command=self.open_folder).pack(side="right")

        to_row = ttk.Frame(root, padding=(10, 0))
        to_row.pack(side="bottom", fill="x")
        ttk.Label(to_row, text="Destinataire :").pack(side="left", padx=(0, 4))
        usual = mail.default_recipient(env)
        self.recipient = tk.StringVar(value=usual)
        offered = [a for a in dict.fromkeys([usual, *mail.choices(env)]) if a]
        ttk.Combobox(to_row, textvariable=self.recipient, values=offered).pack(
            side="left", fill="x", expand=True
        )

        docs_row.pack(side="bottom", fill="x")
        ttk.Button(docs_row, text="Joindre un document", command=self.join).pack(side="left")
        ttk.Button(docs_row, text="Retirer", command=self.unjoin).pack(side="left", padx=6)
        self.joined = ttk.Label(docs_row, text="Aucun document.", wraplength=460)
        self.joined.pack(side="left", fill="x", expand=True)

        self.doubts = tk.Label(
            root, fg=RED, background=BG, justify="left", anchor="w", wraplength=720, padx=10
        )
        self.doubts.pack(side="bottom", fill="x")

        panes = ttk.PanedWindow(root, orient="vertical")
        panes.pack(fill="both", expand=True, padx=10, pady=6)
        frame_t, self.transcript = text_area(panes, "Transcription (modifiable)", 12)
        frame_n, self.note = text_area(panes, "Note", 10)
        panes.add(frame_t, weight=3)
        panes.add(frame_n, weight=2)

        self.resume()
        root.after(300, self.tick)

    # -- recording ---------------------------------------------------------------------

    def _worker(self, session: live.Session, recording: threading.Event) -> live.Worker:
        hint = audio.hint_from_lexicon(self.desk.lexicon())

        def notify(message: str) -> None:
            self.events.put((session, "info", message))

        transcriber = live.part_transcriber(hint, self.env, warn=notify)
        worker = live.Worker(session, transcriber, notify, recording)
        self.workers.append(worker)
        worker.start()
        return worker

    def toggle(self) -> None:
        if self.recording.is_set():
            self.stop()
        else:
            self.start()

    def start(self) -> None:
        session = live.Session(self.desk.new_output_dir())
        recorder = live.Recorder(session)
        try:
            recorder.start()
        except ToolError as e:
            messagebox.showerror("Micro", str(e))
            return
        self.session, self.recorder = session, recorder
        self.slot, self.upcoming = self.upcoming, Slot()
        self.slot.bind(session.folder)
        self.show_documents()
        self.recording = threading.Event()
        self.recording.set()
        self.started = time.monotonic()
        self._worker(session, self.recording)
        self.transcript.delete("1.0", "end")
        self.note.delete("1.0", "end")
        self.doubts.config(text="")
        # A new consultation never inherits the address typed for the previous one.
        self.recipient.set(mail.default_recipient(self.env))
        self.button.config(text="■  Arrêter", fg=FG)
        self.set_status(f"Enregistrement… (dossier {session.folder})")

    def stop(self) -> None:
        if self.recorder:
            self.recorder.stop()
        self.recording.clear()
        self.button.config(text="●  Enregistrer", fg=RED)
        self.set_status("Enregistrement terminé. Fin de la transcription…")

    def resume(self) -> None:
        sessions = live.unfinished_sessions(self.desk.root)
        for session in sessions:
            self._worker(session, threading.Event())
        if sessions:
            self.session = sessions[-1]
            self.slot = Slot(self.session.folder)
            self.show_documents()
            self.show_transcript()
            self.set_status(
                f"Séance interrompue retrouvée ({self.session.folder.name}) : "
                "fin de la transcription en cours, rien n'est perdu."
            )

    # -- documents ---------------------------------------------------------------------

    def join(self) -> None:
        kinds = [("Documents", "*.pdf *.PDF *.jpg *.jpeg *.png *.txt *.md")]
        chosen = filedialog.askopenfilenames(title="Documents du patient", filetypes=kinds)
        if not chosen:
            return
        slot = self.slot if self.recording.is_set() else self.upcoming
        if self.session is not None and not self.recording.is_set():
            here = messagebox.askyesnocancel(
                "Ecrivez",
                "Joindre à la consultation affichée ?\n\n"
                "Oui : la consultation affichée.\nNon : la prochaine (nouveau patient).",
            )
            if here is None:
                return
            slot = self.slot if here else self.upcoming
        self.set_status("Lecture des documents…")
        for name in chosen:
            self.read_document(slot, Path(name))

    def read_document(self, slot: Slot, path: Path) -> None:
        slot.reading += 1

        def work() -> None:
            try:
                self.read.put((slot, path, documents.extract(path, self.env), ""))
            except (ToolError, OSError) as e:
                self.read.put((slot, path, "", str(e)))

        threading.Thread(target=work, daemon=True).start()

    def take_document(self, slot: Slot, path: Path, text: str, error: str) -> None:
        slot.reading -= 1
        if error:
            messagebox.showerror("Document non joint", error)
            return
        slot.add(path, text)
        self.set_status(f"{path.name} lu ({len(text.split())} mots).")
        self.show_documents()

    def unjoin(self) -> None:
        slot = self.upcoming if self.upcoming.names() else self.slot
        if slot.names() and messagebox.askyesno(
            "Ecrivez", f"Retirer : {', '.join(slot.names())} ?"
        ):
            slot.waiting.clear()
            if slot.folder:
                documents.remove_all(slot.folder)
            self.show_documents()

    def show_documents(self) -> None:
        lines = []
        if names := self.slot.names():
            lines.append(f"Joints : {', '.join(names)}")
        if names := self.upcoming.names():
            lines.append(f"Pour la prochaine consultation : {', '.join(names)}")
        self.joined.config(text="\n".join(lines) or "Aucun document.")

    # -- display -----------------------------------------------------------------------

    def set_status(self, text: str) -> None:
        self.status.config(text=text)

    def show_transcript(self) -> None:
        if self.session is None:
            return
        self.transcript.delete("1.0", "end")
        self.transcript.insert("1.0", self.session.transcript())
        self.transcript.see("end")

    def tick(self) -> None:
        if self.recording.is_set():
            elapsed = int(time.monotonic() - self.started)
            self.clock.config(text=f"{elapsed // 60:02d}:{elapsed % 60:02d}")
            if self.recorder and not self.recorder.alive():
                self.set_status("Le micro a décroché : relance de l'enregistrement…")
                try:
                    self.recorder.start()
                except ToolError as e:
                    self.set_status(f"Micro perdu ({e}). Nouvel essai dans un instant.")
        while not self.read.empty():
            self.take_document(*self.read.get_nowait())
        while True:
            try:
                session, kind, message = self.events.get_nowait()
            except queue.Empty:
                break
            self.handle(session, kind, message)
        self.root.after(500, self.tick)

    def handle(self, session: object, kind: str, message: str) -> None:
        if kind == "note":
            self.drafting = False
            self.draft_button.config(state="normal")
            self.note.delete("1.0", "end")
            self.note.insert("1.0", message)
            self.doubts.config(text=numbers.warning(message, self.source))
            try:
                copy_to_clipboard(message)
                self.set_status("Note rédigée et copiée dans le presse-papiers.")
            except ToolError:
                self.set_status("Note rédigée.")
            return
        if kind == "mail":
            self.mail_button.config(state="normal")
            self.set_status(message)
            return
        if kind == "error":
            self.drafting = False
            self.draft_button.config(state="normal")
            self.set_status(message)
            return
        if self.session is None or session is not self.session:
            return
        if message in ("tranche transcrite", "terminé", "tranche illisible ignorée"):
            self.show_transcript()
        if message == "terminé":
            mode = self.session.mode()
            how = f" ({mode})" if mode else ""
            self.set_status(
                f"Transcription terminée{how}. Audio et texte dans {self.session.folder}"
            )
        elif message != "tranche transcrite" or not self.recording.is_set():
            self.set_status(message)

    # -- note --------------------------------------------------------------------------

    def draft(self) -> None:
        if self.drafting:
            return
        if self.session is None:
            messagebox.showinfo("Ecrivez", "Rien à rédiger : enregistre d'abord une séance.")
            return
        if self.recording.is_set():
            messagebox.showinfo("Ecrivez", "Arrête l'enregistrement avant de rédiger.")
            return
        if self.slot.reading:
            messagebox.showinfo("Ecrivez", "Un document est encore en cours de lecture.")
            return
        source = self.transcript.get("1.0", "end").strip()
        if not source:
            messagebox.showinfo("Ecrivez", "La transcription est vide (ou pas encore prête).")
            return
        template = None if self.template.get() == FREE else self.template.get()
        folder = self.session.folder
        source = documents.with_documents(source, folder)
        self.drafting = True
        self.source = source
        self.draft_button.config(state="disabled")
        self.set_status("Rédaction de la note…")

        def work() -> None:
            try:
                note = writer.draft(self.desk, source, template)
                self.desk.save(source, note, template, folder)
                self.events.put((None, "note", note))
            except ToolError as e:
                self.events.put((None, "error", f"Rédaction impossible : {e}. Rien n'est perdu."))

        threading.Thread(target=work, daemon=True).start()

    def copy(self) -> None:
        text = self.note.get("1.0", "end").strip()
        if text:
            try:
                copy_to_clipboard(text)
                self.set_status("Note copiée.")
            except ToolError as e:
                self.set_status(str(e))

    def send_mail(self) -> None:
        text = self.note.get("1.0", "end").strip()
        if not text:
            self.set_status("Pas de note à envoyer.")
            return
        to = self.recipient.get().strip()
        if to and not mail.valid(to):
            self.set_status(f"Adresse invalide : {to}")
            return
        if self.source:
            text = numbers.with_warning(text, self.source)
        self.mail_button.config(state="disabled")
        self.set_status("Envoi du mail…")

        def work() -> None:
            try:
                mail.send(text, self.env, to=to or None)
                sent_to = to or mail.default_recipient(self.env)
                self.events.put((None, "mail", f"Note envoyée à {sent_to}."))
            except ToolError as e:
                self.events.put((None, "mail", f"Envoi impossible : {e}"))

        threading.Thread(target=work, daemon=True).start()

    def open_folder(self) -> None:
        folder = self.session.folder if self.session else self.desk.root / "sorties"
        subprocess.Popen(
            ["xdg-open", str(folder)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )

    def close(self) -> None:
        if self.recording.is_set():
            if not messagebox.askyesno("Ecrivez", "Arrêter l'enregistrement et quitter ?"):
                return
            self.stop()
        busy = [w for w in self.workers if not w.done.is_set()]
        if busy and not messagebox.askyesno(
            "Ecrivez",
            "La transcription n'est pas finie. Quitter quand même ? "
            "Elle reprendra au prochain lancement.",
        ):
            return
        self.root.destroy()


def text_area(parent: tk.Misc, title: str, height: int) -> tuple[ttk.Labelframe, tk.Text]:
    frame = ttk.Labelframe(parent, text=title)
    text = tk.Text(
        frame, wrap="word", height=height, font=("Sans", 11), relief="flat", borderwidth=0,
        padx=8, pady=6, highlightthickness=0, undo=True,
    )  # fmt: skip
    bar = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
    text.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    text.pack(side="left", fill="both", expand=True)
    return frame, text


def apply_palette(root: tk.Tk) -> None:
    """Own every colour: Tk reads ~/.Xdefaults raw, where names may be unknown or clash."""
    for option, value in {
        "*background": BG,
        "*foreground": FG,
        "*selectBackground": ACCENT,
        "*selectForeground": BG,
        "*insertBackground": FG,
        "*activeBackground": FIELD,
        "*activeForeground": FG,
        "*highlightBackground": BG,
        "*highlightColor": ACCENT,
        "*troughColor": FIELD,
        "*Text.background": FIELD,
    }.items():
        root.option_add(option, value, "interactive")
    root.configure(background=BG)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=BG, foreground=FG, fieldbackground=FIELD, bordercolor=FIELD)
    style.configure("TButton", background=FIELD, padding=6)
    style.map("TButton", background=[("active", "#403E3C")], foreground=[("disabled", "#6F6E69")])
    style.configure("TLabelframe", bordercolor=FIELD, lightcolor=BG, darkcolor=BG)
    style.configure(
        "TScrollbar", background=FIELD, troughcolor=BG, arrowcolor=FG, bordercolor=BG,
        lightcolor=FIELD, darkcolor=FIELD,
    )  # fmt: skip
    style.map("TScrollbar", background=[("active", "#403E3C")])
    style.configure("TCombobox", arrowcolor=FG, insertcolor=FG, lightcolor=FIELD, darkcolor=FIELD)
    style.configure("TLabelframe.Label", background=BG, foreground="#878580")
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", FIELD)],
        foreground=[("readonly", FG)],
        selectbackground=[("readonly", FIELD)],
        selectforeground=[("readonly", FG)],
    )


def main() -> int:
    root = tk.Tk()
    apply_palette(root)
    App(root, open_desk())
    root.mainloop()
    return 0
