# Évaluation

Six consultations fictives (`scenarios/*.toml`), lues par des voix de synthèse (piper) avec un
léger bruit de fond, environ 70 secondes chacune. Chaque scénario liste les faits à retrouver :
doses, dates, mesures, négations, et ce qui serait une faute (dose corrigée à l'oral, traitement
d'un autre patient). Aucun patient réel, aucun nom réel.

```
uv run eval/run.py audio                              # voix : piper, par uvx ; ffmpeg requis
uv run eval/run.py transcribe google/gemini-4-hydrogen local/large-v3-turbo
uv run eval/run.py draft google/gemini-4-hydrogen     # par `claude -p`
uv run eval/run.py report
```

Les fichiers produits vont dans `~/.cache/ecrivez-eval`. `transcribe` coûte des appels API,
sauf `local/…`. `MODELE@retention` lève l'exigence de non-conservation.

## Résultats du 24 décembre 2026

| Transcription | Conservation | Faits dans la transcription | Mots faux |
|---|---|---|---|
| `google/gemini-4-hydrogen` (défaut) | aucune | 46/46 | 6,1 % |
| `google/gemini-4-hydrogen` | permise | 46/46 | 5,6 % |
| `google/gemini-3.8-flash` | aucune | 45/46 | 6,9 % |
| `mistralai/voxtral-small-24b-2507` | aucune | 44/46 | 14,2 % |
| Whisper `large-v3-turbo` | locale | 41/46 | 11,2 % |
| `xiaomi/mimo-v2.6-flash` | aucune | 34/46 | 14,8 % |

`gemini-3.8-flash` a écrit 128/84 pour une tension de 138/84 : une erreur plausible, donc
difficile à repérer à la relecture.

| Notes rédigées par `claude -p` à partir de | Faits dans la note | Fautes interdites |
|---|---|---|
| `google/gemini-4-hydrogen` | 46/46 | 0 |
| Whisper `large-v3-turbo` | 46/46 | 0 |

La rédaction a rétabli les noms de médicaments que Whisper avait déformés.

## Limites

- Voix de synthèse nettes, consultations courtes, une seule exécution par modèle : une vraie
  consultation est plus difficile. Un écart d'un ou deux faits ne départage pas deux modèles.
- Les mots faux comptent aussi les nombres écrits autrement (« 10 mg », « dix milligrammes »).
- Les faits sont cherchés par expressions régulières, ajustées en lisant les premières sorties :
  un score parfait ne prouve pas que la note est bien écrite, ni qu'aucun autre détail n'est faux.
- `openai/gpt-6.3-astra` et `xiaomi/mimo-v2.6-pro` n'ont pas pu être évalués.
