# Changelog

## Unreleased

- Documents (PDF, image, text) can be joined to a consultation in the window. Their pages are
  read by an online model that keeps nothing, and the text is used to draft the note.
- New `premiere-tca` template for a first eating-disorder consultation.
- **Breaking:** notes are mailed by ecrivez itself over SMTP, configured in `mail.toml` in the
  data folder. No external `send_email.py` is needed, and `ECRIVEZ_MAIL_COMMAND` is gone.
- The window has a recipient field, filled with the default address.
- The window and the phone page show the default address.

## 0.2.0 (2026-12-25)

- Audio that cannot be decoded is kept in the session's `illisible/` folder. It used to be deleted
  when the session was assembled, although no other copy existed.
- `ECRIVEZ_FALLBACK=local`: after three online failures in a row (no credit, no network), a part
  is transcribed by Whisper on the machine. The page and the window say which mode was used.
  Off by default.
- Doses, dates and measures of a note that its source does not hold are listed under the note:
  terminal, window, phone page and mail. The note itself is not changed.
- Only one local Whisper runs at a time on a machine, across the terminal, window and phone page.
- A Whisper that fails without an error code is reported and tried again; its part used to be
  marked inaudible.
- A connection cut in the middle of an answer is tried again like any other network failure.

## 0.1.0 (2026-12-24)

First release.

- Record or dictate from the terminal, a window (`ecrivez-gui`) or a phone page
  (`ecrivez-web`); get a clean note from a template; correct it with one remark, which is kept.
- Online audio and online drafting only use OpenRouter providers that keep nothing and do not
  train on the data. Without one, the request fails and the audio stays on the machine.
  `ECRIVEZ_ALLOW_RETENTION=1` lifts the rule.
- `ECRIVEZ_TRANSCRIBER=local` now also applies to the window and the phone page, which used to
  ignore it and send the audio online. Any value other than `local` or `online` is refused.
- The default model is no longer routed to Google AI Studio.
- A transcript cut short by the model says so; a note cut short is refused.
- `eval/`: six fictional consultations with synthetic voices, to compare transcription models
  and check the notes for doses, dates, measures and negations.
- Continuous integration on Python 3.13 and 3.14.
