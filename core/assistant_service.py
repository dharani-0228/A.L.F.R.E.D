"""Shared assistant response pipeline used by both ALFRED interfaces."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class AssistantReply:
    text: str
    route: str


def respond_to_message(
    message: str,
    mode: str = "auto",
    *,
    ai_function: Callable | None = None,
    on_chunk: Callable[[str], None] | None = None,
    on_route: Callable[[str], None] | None = None,
) -> AssistantReply:
    """Run a chat turn with one consistent privacy and routing policy.

    Screen-aware requests are always processed locally. Ordinary requests use
    the configured router; its callback reports the actual route, including a
    cloud-to-local fallback, rather than a guessed route.
    """
    if ai_function is None:
        from ai_engine.ai_router import ask_ai
        ai_function = ask_ai

    def report_route(route: str):
        if on_route is not None:
            on_route(route)

    from computer.screen_context import (
        build_screen_context_prompt,
        is_screen_related_request,
    )

    if is_screen_related_request(message):
        if mode == "cloud":
            report_route("privacy")
            return AssistantReply(
                "I keep screen content local for privacy. Switch to Auto or Local "
                "mode before asking about the current page or application.",
                "privacy",
            )
        try:
            from computer.screen_understanding import understand_screen
            screen_report = understand_screen()
            contextual_message = build_screen_context_prompt(message, screen_report)
        except Exception as error:
            report_route("local")
            return AssistantReply(
                "I couldn't inspect the current screen locally: "
                f"{type(error).__name__}: {error}",
                "local",
            )

        # Screen-aware prompts are guaranteed to use the local model.
        # Publish this known route immediately; the router callback below still
        # reports the final route if its local engine later changes behaviour.
        report_route("local")
        route = ["local"]
        def selected_route(selected):
            previous = route[0]
            route[0] = selected
            if selected != previous:
                report_route(selected)

        response = ai_function(
            contextual_message,
            model="local",
            on_chunk=on_chunk,
            on_route=selected_route,
        )
        return AssistantReply(str(response), route[0])

    route = [mode if mode in ("local", "cloud") else "local"]
    def selected_route(selected):
        route[0] = selected
        report_route(selected)

    response = ai_function(
        message,
        model=mode,
        on_chunk=on_chunk,
        on_route=selected_route,
    )
    return AssistantReply(str(response), route[0])
