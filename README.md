# ALFRED

**ALFRED** is a personal AI assistant project under active development.

The long-term vision is to combine a personal assistant, a computer-automation
agent, and a privacy-conscious digital twin.

## ALFRED data storage

ALFRED-owned runtime data is stored under the project folder by default:

- `data/voice_profile.json` — local speaker embedding (not raw recordings).
- `data/models/wespeaker_en_voxceleb_resnet34.onnx` — local speaker model.
- `data/cache/huggingface/` — offline Whisper and Hugging Face model downloads.
- `data/cache/torch/` — PyTorch cache.
- `data/temp/` — ALFRED temporary audio and working files.
- `data/memory/alfred_memory.db` — long-term memories and archived versions.
- `data/memory/groq_usage.db` — local cloud-request usage limits.
- `data/logs/alfred.log` — rotating diagnostic logs.
- `.env` — local configuration and API credentials.

The storage bootstrap redirects model caches, SQLite runtime databases, logs
and temporary files into the repository's `data/` folder. Existing SQLite
databases from earlier versions are copied with SQLite's backup API on first
use, checked for integrity, and left untouched at their old paths as recovery
copies. Existing logs are copied once if a central log does not yet exist.
Set `ALFRED_DATA_DIR` only if you intentionally want another ALFRED-owned
data folder. Ollama is intentionally excluded: its application and models
remain in their existing Windows-managed locations (normally
`%USERPROFILE%\.ollama`). ALFRED removes any inherited `OLLAMA_MODELS`
override so its own startup does not redirect Ollama. No Ollama model files
are moved or deleted.

Python itself, installed packages, Windows audio drivers, and the separately
installed Ollama application remain managed by Windows and their installers;
ALFRED does not relocate system software into the repository.

## Current architecture

- Hybrid AI: local NVIDIA Nemotron 3 Nano 4B through Ollama and cloud AI through Groq.
- A central router chooses local or cloud processing in Auto mode.
- One shared command processor and response pipeline serve both the terminal and desktop interfaces.
- SQLite-based long-term memory with categories and reviewable replacements.
- Optional voice interaction in both interfaces (offline-first faster-whisper; optional online recognition; local system speech output).
- Optional local computer, OCR, Windows UI Automation, and visual-template tools.

## Windows setup

Use Python 3.13 and run these commands from the project folder in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Create your local settings file from the safe example:

```powershell
Copy-Item .env.example .env
```

Open `.env` and add your own `GROQ_API_KEY` only when you want to enable
cloud AI. The key is optional: local NVIDIA Nemotron through Ollama remains
available without it. Groq browser search is enabled by default for the
approved `openai/gpt-oss-120b` cloud model; the model decides when a request
needs current web information. No separate search API key is required.
Set `GROQ_WEB_SEARCH_ENABLED=false` in `.env` to disable it. In Auto mode,
explicit web-search requests and freshness-dependent questions are routed to
cloud; privacy-sensitive requests and screen content remain local.
The example also documents offline voice, language, microphone, and local
speech settings.

Keep `.env` private. Never commit or share your API key. Ollama must be
installed separately and the `nemotron-3-nano:4b` model must be available
locally before using local AI.

Ollama is started and the NVIDIA Nemotron model is warmed in the background when either interface launches. An already-running Ollama server is reused; the interface remains responsive while startup runs.

Start the desktop orb (recommended):

```powershell
python run_gui.py
```

The terminal interface is also available with `python main.py`.

## Optional features

Install only the features you want to use:

```powershell
# Voice input, local speech output, and speaker verification
python -m pip install -r requirements-voice.txt
```

Speech output uses the stable pyttsx3 2.98 release. ALFRED pins this
version because pyttsx3 2.99 has a reported Windows SAPI5 issue where the first
utterance plays but later replies may be silently skipped. After updating the
repository, install the updated voice requirements so the compatible version
replaces any previously installed 2.99 copy.

```powershell
# Download/cache the default Whisper base model for future offline use
python voice_test.py --prepare-offline

# Enrol your voice locally (five short samples; recordings are not saved)
python voice_test.py --enroll-voice

# Check microphone recognition and local speaker playback
python voice_test.py

# Desktop control, OCR, UI Automation, and local icon template matching
python -m pip install -r requirements-desktop.txt
```

Voice input is offline-first. The default `offline` mode uses faster-whisper
locally and never sends microphone audio to Google. Install the optional voice
dependencies and prepare the offline model once while connected to the internet.
When voice mode is activated, ALFRED loads and warms the cached model before
opening the microphone, so the first spoken command does not pay model startup
cost. A microphone badge appears on the compact orb and a VOICE status indicator
stays visible in the full workspace.
The indicator changes between listening, processing, and speaking. Voice
requests receive spoken replies; typed chat remains text-only. ALFRED pauses
microphone capture while speaking so it does not transcribe its own reply.
Speech pickup uses adaptive noise calibration and a limited gain boost for quiet
recordings. ALFRED refreshes the Windows audio-device list before every listening
turn. It automatically prefers a usable microphone from any connected Bluetooth
headset/TWS, then falls back to the Windows default (normally the laptop
microphone) if that headset microphone is unavailable. It does not depend on a
JBL or other brand-specific device name. On output, ALFRED similarly prefers the
connected headset speakers and falls back to the laptop/Windows default speakers
when no headset is connected. Device indexes and supported sample rates are
refreshed rather than saved between connections.

Voice mode transcribes each phrase locally with Whisper, then compares
the audio with your locally enrolled speaker profile before accepting a command.
You do not need to say "ALFRED" before every command; the wake word is optional.
When it is naturally spoken at the beginning of a phrase, ALFRED strips it
before passing the command to the shared command processor. Other voices are
rejected by local speaker verification. In `auto` or `online` transcription
mode, the captured audio is sent to Google's recogniser only after the local
speaker check succeeds; rejected/background speech is never sent. The default
`offline` mode keeps all microphone audio local. Recognised command text then
follows ALFRED's normal Local/Auto/Cloud AI routing. `ALFRED_WAKE_WORD` controls
which optional prefix is stripped, and `ALFRED_SPEAKER_VERIFICATION_THRESHOLD`
controls the local speaker-match threshold in `.env`.

For enrollment, run `python voice_test.py --enroll-voice` and record five
natural 3-5 second samples. ALFRED stores only the speaker embedding in
`data/voice_profile.json`; raw recordings are not saved.
The speaker model is downloaded once and stored locally. To improve matching
across devices, run enrollment again while the other microphone setup is
connected; ALFRED merges the new samples into the same profile. Voice matching
is a best-effort safeguard against other nearby speakers, not a guarantee
against replayed or synthetic recordings.

OCR also requires the separate Windows Tesseract application and English
language data. Once desktop dependencies and Tesseract are installed, ALFRED
supports `read screen` to print recognised text with estimated positions and
confidence, `find text <phrase>` to locate a matching line, and
`understand screen` to show the recognised lines alongside active-window
UI metadata and matches against saved icon templates in one local report.
OCR locally improves contrast and enlarges smaller screenshots before reading;
all screenshots remain in memory. These commands are read-only; they do not click. Use `list windows` to list visible application windows,
`inspect active window` to inspect the focused window, or `inspect window <title>`
to inspect a specific window's accessible controls. UI inspection is read-only
and does not read editable-field contents, click, or type. In Auto or Local mode,
questions about the visible page or application can use a bounded local screen
context built from OCR text and accessible control labels. Screen content is never
sent to Groq; Cloud mode asks you to switch modes before screen-aware questions.
Setup details for screen understanding and visual templates are in
`computer/SCREEN_VISION_SETUP.md`.

## Tests

Install the development test dependency and run the suite:

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Cloud tests use mocks and do not make real Groq API requests.

## Safety and privacy principles

- Keep API keys, credentials, personal tokens, and local databases out of version control.
- Do not send private memories to cloud services without an explicit, informed choice.
- Require approval before consequential actions.
- No autonomous financial transactions or financial autonomy.

## Development status

This project is a work in progress. Features in the long-term vision are not
necessarily implemented yet.

## Creator

DHARANI DHARAN K.S.

## Graphical desktop interface

ALFRED includes a native Windows desktop interface built with Python's
standard-library Tkinter; no separate UI framework is required. Launch it with:

```powershell
python run_gui.py
```

The optional pywebview interface is available on macOS and Linux
through `run_web_gui.py`. On Windows, both `run_gui.py` and
`run_web_gui.py` select the native Tkinter interface because pywebview does
not currently provide a reliably transparent floating window on Windows.
The `ALFRED_USE_WEBVIEW=1` override is intentionally ignored on Windows to
prevent an opaque white square from appearing around the orb.

The WebView workspace opens with the large orb as its centrepiece on supported
platforms. Conversation history stays hidden until you select CHAT in the header.

The interface provides a chat workspace, Auto/Local/Cloud model selection,
screen understanding, saved-memory viewing, Start Menu and Windows-registered
application discovery, and shared open/close commands for apps, websites,
files, folders, and visible windows. Examples include `open calculator`,
`open folder Downloads`, `close calculator`, and `close folder Downloads`.
Both typed and spoken commands use the same command processor; use `help` to
list them. Type `voice on` or `voice off` in either interface to control
hands-free input. Voice commands do not require a wake word: saying "ALFRED" at
the start is optional. Speech transcription and speaker verification run locally
before the recognised command follows the selected AI routing mode. The standalone `voice_test.py` microphone
transcription test can use Google's recogniser when
`ALFRED_SPEECH_RECOGNITION=auto` or `online` is explicitly selected.

Close requests use normal Windows window-close behaviour. ALFRED matches
visible window titles, asks you to choose when more than one window matches,
and closes a matching browser tab rather than the entire browser when you name
a page. Background/tray-only processes and windows whose titles do not identify
the requested target are not force-terminated.
Right-click the compact orb to open its quick menu or exit ALFRED; the expanded
orb panel also includes an explicit Exit ALFRED action. Starting a new chat
clears the local Nemotron conversation context as well as the visible transcript.
The terminal interface is still available with `python main.py`. Use `list apps` to
show Start Menu shortcuts and Windows-registered applications. The same discovery
is available from the desktop app-list action.

The screen-inspection action is local and read-only. It does not send screenshots
or extracted screen text to cloud AI. In Cloud mode, ordinary chat messages and
any search queries needed to answer them are processed through Groq's cloud
service and its built-in browser-search service. Avoid entering credentials,
private records, or other sensitive information in Cloud mode.
