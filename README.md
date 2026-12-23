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

Create a `.env` file in the project root with your Groq settings:

```text
GROQ_API_KEY=your_key_here
GROQ_BASE_URL=https://api.groq.com/openai/v1
GROQ_MODEL=openai/gpt-oss-120b
```

Keep `.env` private. Never commit or share your API key. Ollama must be
installed separately and the `nemotron-3-nano:4b` model must be available
locally before using local AI.

Ollama is started and the NVIDIA Nemotron model is warmed in the background when either interface launches. An already-running Ollama server is reused; the interface remains responsive while startup runs.

Start ALFRED with:

```powershell
python main.py
```

## Optional features

Install only the features you want to use:

```powershell
# Voice input and local system speech output
python -m pip install -r requirements-voice.txt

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
Speech pickup uses a more sensitive adaptive threshold and a limited gain boost
for quiet recordings. Before each listening session ALFRED checks the currently
available inputs and automatically prefers a connected Bluetooth/headset
microphone; if none is available, it uses the Windows default input. Connecting
or disconnecting a headset while ALFRED is open is detected on the next turn.
`python voice_test.py` lists devices and marks the input ALFRED will use. Set
`ALFRED_MICROPHONE_DEVICE_INDEX=<index>` in `.env` only if you want to override
automatic selection. The recogniser defaults to Indian English
(`ALFRED_SPEECH_LANGUAGE=en-IN`); change this setting to match your spoken
language. The default recognition mode is `offline`. The optional modes are
`ALFRED_SPEECH_RECOGNITION=auto` (try Google first, then local Whisper) and
`ALFRED_SPEECH_RECOGNITION=online` (require Google). The default offline model
is Whisper `base`; change it with `ALFRED_OFFLINE_STT_MODEL` (for example,
`small`). The default execution device is `auto`: ALFRED attempts a supported
NVIDIA GPU compute type and falls back to CPU int8 if CUDA is not usable. Set
`ALFRED_OFFLINE_STT_DEVICE=cpu` to force CPU, or `cuda` to require GPU
acceleration. faster-whisper GPU execution requires CUDA 12 cuBLAS and cuDNN 9;
see the [official faster-whisper installation notes](https://github.com/SYSTRAN/faster-whisper#gpu).
The model must be downloaded once before disconnecting from the internet.
The model is loaded and warmed when voice mode starts, then reused between
commands. Local inference still takes some time depending on hardware and the
length of the recording; offline mode removes network waiting, not all compute
time. Use `ALFRED_SPEECH_LANGUAGE=en-IN` for Indian English or set another
supported language code (for example, `ta-IN` for Tamil). Do not use hosted
recognition for sensitive conversations.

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
screen understanding, saved-memory viewing, Start Menu and Windows-registered application discovery, app/site/folder launching,
and safe file and folder search/read/open commands. AI requests, built-in commands, computer inspection, and voice capture run in background workers so the window remains responsive. The same built-in commands are available from both interfaces; use `help` to list them. Type `voice on` or `voice off` in either interface to control hands-free input. Offline mode keeps microphone audio and speech output on the computer. Google receives audio only when `ALFRED_SPEECH_RECOGNITION=auto` or `online` is explicitly selected.
Right-click the compact orb to open its quick menu or exit ALFRED; the expanded
orb panel also includes an explicit Exit ALFRED action. Starting a new chat
clears the local Nemotron conversation context as well as the visible transcript.
The terminal interface is still available with `python main.py`. Use `list apps` to
show Start Menu shortcuts and Windows-registered applications. The same discovery
is available from the desktop app-list action.

The screen-inspection action is local and read-only. It does not send screenshots
or extracted screen text to cloud AI. The Cloud AI mode may send ordinary chat
messages to Groq; avoid entering credentials or sensitive information there.
