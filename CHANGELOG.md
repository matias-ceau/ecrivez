# Changelog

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
