"""Local-only explanation of a read-only screen inspection."""
from __future__ import annotations

def explain_screen(report: dict) -> str:
    if not isinstance(report, dict):
        return "I couldn't obtain a reliable screen inspection report."
    from core.assistant_service import _screen_prompt
    from ai_engine.local_ai import ask_local_ai
    answer = ask_local_ai(_screen_prompt("Explain what is visible on my screen.", report))
    return str(answer).strip() + "\n\nPrivacy: this screen inspection was processed locally and was read-only."
