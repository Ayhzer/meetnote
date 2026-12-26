# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Running the app

```bat
cd pc
start.bat          # Launches meetnote-tray.py via py -3.12 (no console window)
stop.bat           # Kills the process
```

To run directly (with console output for debugging):
```bat
py -3.12 pc\meetnote-tray.py
```

## Building the distributable

```bat
cd pc
py -3.12 build_spec.py    # Generates meetnote.spec, runs PyInstaller, signs EXE
```

Output lands in `pc\dist\MeetNote-<VERSION>\` (version from `pc/version.py`, also embedded in the exe's Properties → Details via `build_version.py`). The build script also copies Whisper models from the HF cache (`~/.cache/huggingface/hub/`) into the bundle. The `build_spec_slim.py` variant omits some models for a smaller build.

## Architecture

The PC app pushes to a Notion database used as the backend:

**PC app (`pc/`)** — Windows tray application (Python 3.12, tkinter):
- `meetnote-tray.py` — monolithic entry point (~4400 lines). Contains: UI, recording engine, job queue, transcription pipeline, history panel. All UI state is module-level globals.
- `config.py` — **gitignored**, must be created manually before first run (see README). Contains audio/path/Whisper/Notion settings.
- `user_config.py` — runtime settings persisted to `%APPDATA%/MeetNote/settings.json` (Notion token, database ID, EWS credentials, exclusion lists). Loaded at startup and overrides `config.py`.
- `history.py` — JSON persistence of job history at `%APPDATA%/MeetNote/history.json` (100 entries max).
- `notion_push.py` — Notion REST API (v2026-03-11): creates pages, uploads mail attachments via 2-step file_uploads API (audio is no longer sent), handles batching (100-block limit).
- `outlook_cal.py` — Calendar integration: tries EWS via `exchangelib` first, falls back to COM/MAPI via `win32com`. Filters OOO, all-day, and >12h events.
- `ews_cal.py` — EWS-specific calendar access (Nouvel Outlook / Exchange on-premise via NTLM).
- `calendar_digest.py` — Builds a 15-day agenda from Outlook and pushes it to Notion once per day.
- `teams_roster.py` — Reads Teams log files to extract participant names. `TeamsRosterWatcher` polls every 15s during recording.
- `outlook_mail.py` — Outlook mail reading (for attachments feature).
- `whisper_local.py` — Standalone Whisper helper (used outside the tray context).
- `coffre.py` — Deposits each transcript as a Markdown note into `00_A-traiter/` of an optional vault (`coffre_dir` setting). Never overwrites, moves or deletes a note; the vault's own `CLAUDE.md` is authoritative for names and headers. `retention.py` and `passe_conservation.py` must never touch the vault.
- `perf_profile.py` — Decides how much of the machine transcription may use: `(streams, threads)` from cores, free RAM, AC/battery, CPU load, recording in progress. Unit tests in `test_perf_profile.py`; `test_transcription_parallele.py` is the slow integration test proving parallel output matches serial.

**Shared:**
- `shared/prompt_agent_claude.md` — Claude Desktop prompt for automated Notion processing

## Job pipeline

Jobs flow through these states: `queued → running → done / error` for `status_transcript`; `status_coffre` and `status_notion` are two further independent steps (`pending → running → done / error / skipped`). A single daemon worker thread (`_worker_loop`) processes the queue sequentially to avoid CPU overload. Jobs can be re-queued from the history panel for any step. `_remettre_en_file` refuses a job already queued, waiting for a model or running; `_reprendre_jobs_en_plan` is the only startup resume. A job that has a `notion_url` is never pushed again automatically. Queue and step tests run the real tray functions through `banc_tray.py` (the tray itself is not importable in tests).

Pipeline steps in order:
1. Archive audio: WAV → Opus 24 kbps via ffmpeg (fallback: copy as WAV) → `Documents/MeetNote/audio/`
2. Transcribe: faster-whisper (CPU, int8). Splits audio at 10-min segments, transcribed **in parallel** when the machine allows — `perf_profile.py` decides `(streams, threads)` from physical cores, free RAM, AC/battery, CPU load and whether a recording is running. Measured on 8 cores: 2 streams × 4 threads = 26 % faster than serial; raising `cpu_threads` alone gains nothing (Whisper decoding is autoregressive). User setting in Settings → Général. Applies MFCC+DBSCAN diarization (no external deps). Speakers are labelled `SPKR_1`, `SPKR_2`… (or the Teams name when known), with no voice-based gender detection (labelling logic in `diarisation_etiquettes.py`).
3. Save transcript: `Documents/MeetNote/transcripts/transcript_YYYYMMDD_HHMMSS.txt`
4. Deposit into the vault, if configured (not for Agenda and Email jobs). A failure here never blocks Notion, and vice versa.
5. Push to Notion (or save to file if output_mode = "fichier")

## Audio capture

Three modes (WASAPI loopback via `pyaudiowpatch`, fallback to `soundcard`):
- Mic only: `sounddevice` callback
- Loopback: WASAPI loopback thread
- Mixed: two parallel reader threads, merged 60% mic / 40% loopback every 100ms

Audio processing: `scipy.signal.resample_poly` for resampling, `noisereduce` for denoising (stationary, prop_decrease=0.75).

## Configuration files (not in git)

| File | Location | Purpose |
|------|----------|---------|
| `pc/config.py` | repo root | Audio/path/Whisper defaults |
| `settings.json` | `%APPDATA%/MeetNote/` | User settings (token, DB ID, EWS) |
| `history.json` | `%APPDATA%/MeetNote/` | Job history |

EWS credentials (password) are stored in the Windows Credential Manager via `keyring`.

## Key dependencies

- `faster-whisper` — local transcription (models downloaded to `~/.cache/huggingface/hub/`)
- `pyaudiowpatch` — WASAPI loopback (not in requirements.txt, installed separately)
- `pycaw` — Windows master volume control
- `exchangelib` — EWS calendar access
- `pywin32` — COM/MAPI Outlook and Win32 APIs
- `ffmpeg` — Audio compression and format conversion (must be in PATH or bundled)

`pyaudiowpatch` is a runtime dependency for loopback recording but is not listed in `requirements.txt` — install manually if needed.

## Notion database schema

The target database needs these exact property names: `Titre` (title), `Date` (date), `Participants` (select or multi_select), `Source` (select: PC/Mobile/Agenda), `Statut` (select: À traiter/Traité), `Type` (select), `Durée (min)` (number), `Modèle Whisper` (select).

# Regles de developpement (kit unique)
@.claude/regles/regles-dev.md