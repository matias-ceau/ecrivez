# Ecrivez

Une secrétaire médicale dans le terminal : on dicte en vrac, ou on enregistre
une consultation, et on récupère une observation ou un compte rendu propre,
selon ses propres trames. Une remarque suffit pour corriger, et elle est retenue.

```
uv tool install git+https://github.com/matias-ceau/ecrivez@v0.2.0
ecrivez
```

Un menu à une touche s'affiche : enregistrer une consultation, dicter, partir
d'un fichier audio ou d'un texte tapé. Le document sort en fichier texte dans le
dossier de données, et dans le presse-papiers.

## Fenêtre (`ecrivez-gui`)

Un bouton pour enregistrer une consultation. L'audio est écrit par tranches de deux
minutes, chacune transcrite dès qu'elle est close : le texte apparaît pendant la
consultation. Si l'ordinateur s'arrête, on perd au plus quelques secondes ; la séance
interrompue est reprise (transcription puis assemblage) au lancement suivant. Une panne
de réseau ne coupe pas l'enregistrement, la transcription réessaie seule.

« Envoyer par mail » envoie la note au destinataire affiché à côté du bouton : l'adresse
habituelle, modifiable avant l'envoi. L'objet ne contient que la date. Le compte se règle une
fois dans `mail.toml`, dans le dossier de données (créé avec un modèle commenté) :

```toml
host = "smtp.gmail.com"
user = "moi@gmail.com"
to = "moi@exemple.fr"                     # destinataire par défaut (sinon : user)
password_command = "pass show mail/smtp"  # ou password = "..."
```

Le Python fourni par `uv` a un Tk sans polices modernes : installer avec celui du système,
`uv tool install --python /usr/bin/python3 -e .` (paquet `tk`).

« Joindre un document » (PDF, image, texte) ajoute un courrier ou des résultats à la
consultation : chaque page est lue par un modèle en ligne (OpenRouter,
`ECRIVEZ_DOCUMENT_MODEL`, défaut `anthropic/claude-sonnet-5.6`), puis le texte est donné au
rédacteur avec la transcription. La trame `premiere-tca`
est faite pour une première consultation. Les documents, avec l'identité du patient,
quittent donc la machine dès qu'on les joint. La page téléphone ne permet pas encore d'en joindre.

## Téléphone (`ecrivez-web`)

Une page web privée, installable sur l'écran d'accueil du téléphone : enregistrer (l'audio
part à la maison toutes les cinq secondes et reste dans le téléphone tant qu'il n'est pas
confirmé), ou envoyer un fichier du dictaphone ; puis transcription, note, copie, mail.
Le serveur n'écoute que sur `127.0.0.1` et exige un code d'accès (créé au premier
lancement dans `$ECRIVEZ_DATA/web-code`, saisi une fois par appareil). On l'expose par un
relais HTTPS qui ne déchiffre pas en route :

```
ecrivez-web --port 8377
tailscale serve  --bg --https=8443 http://127.0.0.1:8377   # réseau Tailscale seulement
tailscale funnel --bg --https=8443 http://127.0.0.1:8377   # ou : adresse publique
```

Avec `ecrivez-web --auto`, la note est rédigée puis envoyée par mail dès que la séance
est finie, sans rien toucher. Le menu « Mail » de la page choisit l'adresse : l'habituelle
(`to` dans `mail.toml`), une de ses `choices`, une adresse tapée, ou pas de mail. La page se rouvre et enregistre même quand la maison est injoignable :
l'audio reste dans le téléphone et part à la prochaine ouverture de la page avec du réseau.

Détails et cas limites : [spec](docs/superpowers/specs/2026-11-19-mobile.md).

## Dossier de données

Privé, hors de ce repo : `$ECRIVEZ_DATA`, par défaut `~/.local/share/ecrivez/`.

| Élément | Rôle |
|---|---|
| `trames/*.md` | Trames de documents (une par fichier) ; `tca` et `psy` fournies |
| `exemples/*.md` | Documents déjà rédigés, modèles de style |
| `lexique.md` | Termes à reconnaître dans la transcription |
| `regles.md` | Consignes de style retenues |
| `mail.toml` | Compte d'envoi et destinataire par défaut |
| `sorties/` | Par date : `note.txt`, `source.txt`, `audio.flac` (`audio.webm` depuis un navigateur), `transcription.txt`. L'audio et les notes sont gardés sans limite de durée. Les tranches provisoires sont retirées une fois réunies dans l'audio final ; une tranche indéchiffrable est gardée dans `illisible/` |

## Prérequis

`claude` (Claude Code, connecté à un abonnement), `ffmpeg`, `pw-record` (PipeWire), `wl-copy`.
Pour les documents joints : `pdftoppm` (poppler) et une clé OpenRouter.

## Confidentialité

ecrivez traite des consultations. Voici où va chaque donnée :

| Étape | Où | Ce qui est imposé |
|---|---|---|
| Transcription en ligne | OpenRouter, puis le fournisseur du modèle | Chaque requête exige un fournisseur qui ne conserve rien et ne s'entraîne pas sur les données (`zdr`, `data_collection: deny`). S'il n'y en a aucun, la requête échoue et l'audio reste sur la machine. |
| Transcription locale | la machine | Rien ne sort (`ECRIVEZ_TRANSCRIBER=local`). |
| Lecture des documents joints | OpenRouter, puis le fournisseur du modèle | Même exigence que la transcription en ligne. Aucun plugin d'extraction tiers. |
| Rédaction par défaut | `claude -p` | La transcription part chez Anthropic, aux conditions de l'abonnement : ecrivez ne peut pas y imposer la non-conservation. |
| Rédaction en ligne | OpenRouter (`ECRIVEZ_DRAFT_MODEL`) | Même exigence que la transcription en ligne. |
| Envoi par mail | le serveur SMTP de `mail.toml` | La note part en clair par le service de mail choisi. |
| Fichiers | `$ECRIVEZ_DATA` | Audio, transcriptions et notes restent là, non chiffrés par ecrivez, jusqu'à leur suppression à la main. |

La non-conservation est un engagement des fournisseurs, pas une preuve, et ne vaut pas
certification HDS. ecrivez est un outil personnel, pas un dispositif médical : l'accord du
patient, le cadre légal et la relecture de chaque note restent à la charge du médecin.

`ECRIVEZ_ALLOW_RETENTION=1` lève l'exigence, par exemple pour un essai sans patient. Un serveur choisi par
`OPENAI_BASE_URL` reçoit l'audio sans cette exigence, qui est propre à OpenRouter.

## Transcription

- En ligne dès que `OPENROUTER_API_KEY` est définie (à défaut, `OPENAI_API_KEY` avec
  `OPENAI_BASE_URL`) : l'audio est envoyé par tranches de 10 minutes, modèle
  `ECRIVEZ_AUDIO_MODEL` (défaut `google/gemini-4-hydrogen`). `ECRIVEZ_AUDIO_PROVIDERS` limite
  les fournisseurs OpenRouter et fixe leur ordre ; l'exigence de confidentialité demeure.
- Sinon, ou avec `ECRIVEZ_TRANSCRIBER=local` : commande `whisper` (openai-whisper),
  modèle `ECRIVEZ_WHISPER_MODEL` (défaut `large-v3-turbo`). Les voix ne sont pas distinguées.
  Ce réglage vaut aussi pour la fenêtre et la page téléphone.
- `ECRIVEZ_FALLBACK=local` : quand le service en ligne échoue trois fois de suite (crédit épuisé,
  réseau coupé…), la tranche passe à Whisper, sur la machine. Les suivantes essaient d'abord en
  ligne, une fois. Whisper ne tourne que pour une tranche à la fois, il est plus lent et ne
  distingue pas les voix ; la page et la fenêtre indiquent le mode utilisé. Sans ce réglage,
  la fenêtre et la page réessaient en ligne sans fin, et la commande `ecrivez` s'arrête en
  gardant l'audio. Le secours ne couvre que la transcription : une note rédigée en ligne
  (`ECRIVEZ_DRAFT_MODEL`) a toujours besoin de crédit.

## Rédaction

Par `claude -p` (abonnement). Si `ECRIVEZ_DRAFT_MODEL` est définie (par exemple
`anthropic/claude-opus-5.5`), la note est rédigée par ce modèle via le même compte en
ligne que la transcription : utile là où `claude` ne s'installe pas.

## Contrôle des nombres

Chaque nombre, mois ou jour de la semaine de la note est cherché dans la source (transcription,
texte joint, remarques faites dans le terminal), en chiffres ou en lettres. Ceux qui n'y sont pas sont listés sous
la note, à l'écran et dans le mail ; la note elle-même n'est pas modifiée, et « Copier » ne
prend que la note. Le contrôle ne voit ni un nombre présent dans la source mais attribué au
mauvais médicament, ni un nombre mal entendu dès la transcription.

## Qualité mesurée

Sur six consultations fictives lues par des voix de synthèse, le modèle par défaut retrouve
46 faits sur 46 (doses, dates, mesures, négations), Whisper en local 41 sur 46. Les notes rédigées
à partir de l'un comme de l'autre contiennent les 46 faits, sans erreur interdite. L'échantillon
est petit et plus facile qu'une vraie consultation : [méthode, résultats et limites](eval/README.md).

Voir [SPEC.md](SPEC.md).
