# ALFRED

**ALFRED** is a personal AI assistant project under active development.

The long-term vision is to combine a personal assistant, a computer-automation agent, and a privacy-conscious digital twin.

## Current direction

- Hybrid AI architecture: local and cloud models.
- Local inference through Ollama using NVIDIA Nemotron 3 Nano 4B.
- Cloud inference through Groq using the configured approved model.
- SQLite-based long-term memory.
- A central AI router to select the appropriate model.

## Development status

This project is a work in progress. Features in the long-term vision are not necessarily implemented yet.

## Planned capabilities

- Voice input through the built-in microphone and spoken responses through the system speakers (initial online speech-recognition version).
- Computer and application automation with user approval for consequential actions.
- Task planning, progress tracking, and recovery.
- Multi-device support.
- A user-controlled memory system with privacy safeguards.

## Voice interaction (initial version)

- Start ALFRED normally, then type `voice on` to enable hands-free interaction.
- Say `voice off` to return to keyboard mode, or say `exit` to shut down.
- Run `python voice_test.py` from the project root to test microphone capture and spoken output.
- The current speech-to-text implementation uses Google's hosted recognition service. Recorded audio is sent to that service; do not use this mode for sensitive conversations.
- The microphone index and recognition language can be configured with `ALFRED_MICROPHONE_INDEX` and `ALFRED_SPEECH_LANGUAGE`.

## Safety and privacy principles

- Keep API keys, credentials, personal tokens, and local databases out of version control.
- Do not send private memories to cloud services without an explicit, informed choice.
- Require user approval before consequential actions.
- No autonomous financial transactions or financial autonomy.

## Local development

The project is being developed on Windows with Python. Follow the setup instructions added as the project structure and dependencies are finalized.

## Creator

DHARANI DHARAN K.S.
