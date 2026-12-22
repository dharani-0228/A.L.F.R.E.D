from core.assistant_service import respond_to_message


def test_screen_questions_are_forced_to_local_mode(monkeypatch):
    monkeypatch.setattr("computer.screen_context.is_screen_related_request", lambda _message: True)
    monkeypatch.setattr(
        "computer.screen_context.build_screen_context_prompt",
        lambda message, _report: "LOCAL CONTEXT: " + message,
    )
    monkeypatch.setattr(
        "computer.screen_understanding.understand_screen",
        lambda: {"window": {}},
    )
    calls = []
    routes = []

    def fake_ai(message, **kwargs):
        calls.append((message, kwargs["model"]))
        kwargs["on_route"]("local")
        return "Read locally."

    result = respond_to_message(
        "What is on the website?",
        "auto",
        ai_function=fake_ai,
        on_route=routes.append,
    )
    assert result.text == "Read locally."
    assert result.route == "local"
    assert calls == [("LOCAL CONTEXT: What is on the website?", "local")]
    assert routes == ["local"]


def test_screen_questions_never_capture_or_send_content_in_cloud_mode(monkeypatch):
    monkeypatch.setattr("computer.screen_context.is_screen_related_request", lambda _message: True)
    monkeypatch.setattr(
        "computer.screen_understanding.understand_screen",
        lambda: (_ for _ in ()).throw(AssertionError("must not capture in cloud mode")),
    )
    calls = []
    result = respond_to_message(
        "What is on this page?",
        "cloud",
        ai_function=lambda *args, **kwargs: calls.append(args),
    )
    assert result.route == "privacy"
    assert "keep screen content local" in result.text
    assert calls == []


def test_actual_router_route_is_forwarded_to_ui(monkeypatch):
    monkeypatch.setattr("computer.screen_context.is_screen_related_request", lambda _message: False)
    calls = []

    def fake_ai(message, **kwargs):
        kwargs["on_route"]("local")
        return "Cloud failed; local fallback completed."

    result = respond_to_message(
        "Debug this complicated program",
        "auto",
        ai_function=fake_ai,
        on_route=calls.append,
    )
    assert result.route == "local"
    assert calls == ["local"]
