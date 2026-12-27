# MeetNote

Enregistrement de réunions → Transcription Whisper → Notion

## Architecture

- **PC** : Icône systray Windows, enregistrement audio via sounddevice, transcription faster-whisper locale, push Notion

## Setup

### 1. PC

Dépendances :
```bash
pip install -r requirements.txt
pip install pycaw noisereduce psutil  # dépendances supplémentaires non listées dans requirements.txt
```

Le fichier `requirements.txt` inclut : `faster-whisper`, `sounddevice`, `soundcard`, `soundfile`, `numpy`, `scipy`, `scikit-learn`, `pystray`, `Pillow`, `requests`, `pywin32`.

> **Important** : créer le fichier `pc/config.py` (gitignored) à partir du modèle ci-dessous avant le premier lancement :
> ```python
> import os
> SAMPLE_RATE = 16000
> CHUNK_SECONDS = 5
> _BASE = os.path.join(os.path.expanduser("~"), "Documents", "MeetNote")
> AUDIO_ARCHIVE_DIR = os.path.join(_BASE, "audio")
> TRANSCRIPT_DIR    = os.path.join(_BASE, "transcripts")
> TEMP_DIR          = os.path.join(_BASE, "tmp")
> WHISPER_MODEL    = "medium"
> WHISPER_LANGUAGE = "fr"
> TRANSCRIPTION_SEGMENT_MIN = 10
> NOTION_TOKEN       = ""
> NOTION_DATABASE_ID = ""
> ```

Lancer :
```
double-clic start.bat
```

#### Interface — "Digital Control Room"

L'application s'ouvre dans une fenêtre tkinter avec une icône systray. L'interface adopte un design Stitch "Digital Control Room" en 2 colonnes :

- **Sidebar de navigation gauche** : Settings, Audio, Transcripts, History, Quit
- **Colonne gauche** :
  - **Audio Source** : sélection Mic / Loopback / Mixed
  - **Meeting** : nom de réunion auto-rempli depuis le calendrier Outlook (win32com, polling 60 s, filtre OOO/allday/durée > 12 h)
  - **Transcription** : choix du modèle Whisper et de la langue
  - **Levels** : MIC LEVEL (vu-mètre), TRANSCRIPTION progress, slider REC GAIN (0.5×–4×), slider WIN VOLUME (via pycaw)
- **Colonne droite** :
  - Boutons d'action : START RECORDING, Stop and transcribe, Stop without transcribing, Cancel
  - Indicateur de statut (dot coloré) : gris / vert / jaune selon l'état
  - System Console avec timestamps et tags colorés (erreurs en rouge)

#### Étapes indépendantes

Les trois étapes sont découplées et chacune est relançable indépendamment depuis l'historique :
1. **Enregistrement audio** → archivé dans `Documents\MeetNote\audio\` (opus via ffmpeg ou wav en fallback)
2. **Transcription** (faster-whisper, local) → sauvegardée dans `Documents\MeetNote\transcripts\` avec timestamps `[HH:MM:SS]` par segment. Diarisation automatique (MFCC + DBSCAN) : identification des locuteurs `SPKR_1`, `SPKR_2`… (ou leur nom Teams quand il est connu), sans aucune détection de sexe.
3. **Upload Notion** → ou export fichier local selon le mode choisi dans les paramètres

#### Dépôt dans un coffre Markdown (facultatif)

En plus de Notion, MeetNote peut déposer chaque transcription sous forme de note Markdown dans le dossier `00_A-traiter/` d'un coffre de notes (dossier synchronisé, par exemple).

- **Réglage** : Settings → onglet **Coffre**, champ dossier. Vide : dépôt désactivé. Le dossier n'est accepté que s'il contient un fichier `CLAUDE.md` et un dossier `00_A-traiter/`.
- **Quand** : après la transcription et avant Notion, quel que soit le mode de sortie. Les deux étapes sont indépendantes : l'échec de l'une ne bloque pas l'autre. Les jobs Agenda et Email ne sont pas déposés.
- **Fichier** : `TR_AAAA-MM-JJ_HHMM_titre-court.md`. Une note existante n'est jamais modifiée ni écrasée, et une retranscription ne la redépose pas. Un nom déjà présent dans le coffre reçoit le suffixe `_2`, `_3`…
- **Date** : début de l'enregistrement ou de la réunion Teams. Pour un audio ou un texte importé, MeetNote ne connaît que l'heure de l'import : c'est elle que porte la note.
- **Historique antérieur** : activer le coffre ne dépose pas les anciens enregistrements ; le bouton **→ Coffre** permet de le faire au cas par cas.
- La durée de conservation ne s'applique pas au coffre : MeetNote n'y supprime rien.

#### Fenêtre Historique

Accessible via la sidebar (History). Affiche des cartes avec :
- Badges de statut colorés : AUDIO / TRANSCRIPT / NOTION / COFFRE
- Boutons contextuels : Transcribe (avec sélecteur de modèle), Re-transcribe, → Notion, View txt, Open Notion
- **→ Coffre** (ou **↺ Coffre** si la note a déjà été déposée), quand la transcription est disponible et le coffre configuré. **↺ Coffre** ne crée rien tant que la note existe encore dans le coffre configuré : à sa place d'origine, ou dans `00_A-traiter/`, `Transcriptions/<mois>/`, `RH/Transcriptions/`, `RH/A-arbitrer/` ou `_a-supprimer/`. Déplacée dans un autre dossier, elle est recréée
- Bouton Delete (suppression de l'entrée)
- **Bouton "🗑 Supprimer"** : supprime en masse tous les jobs terminés (transcription faite, et Notion comme coffre faits ou sans objet)
- Retranscrire un enregistrement qui a déjà sa page Notion ne la renvoie pas : le badge NOTION reste en attente jusqu'à **↺ Re-push Notion**, qui crée une nouvelle page. La transcription n'est pas purgée d'ici là
- **Bouton "📝 Transcrire tout"** : met en queue tous les jobs en attente ou en erreur
- Bouton Import audio (supporte wav, mp3, opus, ogg, m4a, flac, webm, mp4) : le fichier d'origine n'est jamais modifié ni supprimé, MeetNote en archive une copie

#### Paramètres

Modal Settings : Notion token (avec toggle afficher/masquer), Database ID, mode de sortie (Notion ou fichier local uniquement), dossier du coffre (onglet Coffre).

#### Instance unique

Au démarrage, l'instance précédente est automatiquement terminée via un fichier PID.

#### Qualité audio

- Resampling via `scipy.signal.resample_poly`
- Débruitage via `noisereduce` (prop_decrease=0.75, stationary)
- Mix Mixte : 60 % mic / 40 % loopback

### 2. Notion

Créer la database **Transcripts** avec ces propriétés :

| Propriété | Type | Valeurs |
|-----------|------|---------|
| Titre | title | — |
| Date | date | — |
| Participants | select | noms des participants |
| Source | select | PC / Agenda |
| Statut | select | À traiter / Traité |
| Type | select | Gouvernance / Technique / Projet / RH / Fournisseur / Autre / A classifier |
| Durée (min) | number | — |
| Modèle Whisper | select | tiny / base / small / medium / large-v3 |

Créer une intégration sur [notion.so/my-integrations](https://www.notion.so/my-integrations) et partager la database avec elle.

### 3. Agent Claude (traitement automatique)

Claude Desktop + connecteur Notion → coller le contenu de [`shared/prompt_agent_claude.md`](shared/prompt_agent_claude.md)
après y avoir remplacé les noms de bases par les tiens. Le prompt traite les transcripts dont
`Statut` vaut « À traiter » (3 au plus par exécution), rédige pour chacun un compte rendu
(résumé, décisions, plan d'actions avec responsable et échéance) puis passe `Statut` à « Traité ».
Il ne recopie jamais de donnée de santé ni RH hors d'une base dédiée.

## Utilisation PC

1. Double-clic `start.bat`
2. L'icône apparaît dans le systray et la fenêtre s'ouvre
3. Sélectionner la source audio (Mic / Loopback / Mixed)
4. Vérifier/saisir le nom de la réunion (auto-rempli depuis Outlook si disponible)
5. Cliquer **START RECORDING**
6. En fin de réunion :
   - **Stop and transcribe** : archive l'audio et lance la transcription immédiatement
   - **Stop without transcribing** : archive l'audio uniquement, transcription à relancer plus tard depuis l'historique
7. Après transcription, cliquer **→ Notion** depuis la carte historique pour uploader
8. Lancer l'agent Claude pour le traitement
