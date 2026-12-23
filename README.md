# ALFRED

**ALFRED** is a personal AI assistant project under active development.

The long-term vision is to combine a personal assistant, a computer-automation
agent, and a privacy-conscious digital twin.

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
# Voice input and local system speech output
python -m pip install -r requirements-voice.txt
Speech output uses the stable pyttsx3 2.98 release. ALFRED pins this
version because pyttsx3 2.99 has a reported Windows SAPI5 issue where the first
utterance plays but later replies may be silently skipped. After updating the
repository, install the updated voice requirements so the compatible version
replaces any previously installed 2.99 copy.

# Download/cache the default Whisper base model for future offline use
python voice_test.py --prepare-offline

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
turn, uses the current Windows default recording device first, and falls back to
other devices only when the selected microphone cannot be opened. It ignores
output-only Bluetooth endpoints, validates any configured device index against
the fresh list, and resets microphone calibration when the input changes.
Connecting or disconnecting a headset while ALFRED is open is detected on the
next turn. Windows device indexes can change after Bluetooth reconnects; prefer
the stable-name setting `ALFRED_MICROPHONE_DEVICE=JBL Tune Beam 2` in `.env`
when you need to pin a particular microphone. The older
`ALFRED_MICROPHONE_DEVICE_INDEX=<index>` setting remains supported but is
validated each time and will safely fall back if the index is stale.

Speech output remains local through Windows SAPI/pyttsx3 and follows the current
Windows default playback device. ALFRED checks for a changed default speaker
between utterances and refreshes the speech engine when the endpoint changes.
Choose the microphone and speaker independently in Windows Settings >
System > Sound. The voice diagnostic lists both input and output devices and
marks the recording device ALFRED will use.

OCR also requires the separate Windows Tesseract application and English
language data. Once desktop dependencies and Tesseract are installed, ALFRED
supports `read screen` to print recognised text, `find text <phrase>` to
locate a matching line, and `understand screen` to combine OCR, active-window
UI metadata, and matches against saved icon templates in one local report. These commands are read-only; they do not click. Use `list windows` to list visible application windows,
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

The interface provides a chat workspace, Auto/Local/Cloud model selection,
screen understanding, saved-memory viewing, Start Menu and Windows-registered
application discovery, and shared open/close commands for apps, websites,
files, folders, and visible windows. Examples include `open calculator`,
`open folder Downloads`, `close calculator`, and `close folder Downloads`.
Both typed and spoken commands use the same command processor; use `help` to
list them. Type `voice on` or `voice off` in either interface to control
hands-free input. Offline mode keeps microphone audio and speech output on the
computer. Google receives audio only when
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
