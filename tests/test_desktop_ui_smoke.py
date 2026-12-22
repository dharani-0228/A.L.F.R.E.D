"""Builds the real window when a display is available (skipped otherwise)."""

import pytest

tk = pytest.importorskip("tkinter")

from interface.desktop_ui import AlfredDesktopApp  # noqa: E402


@pytest.fixture
def app():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tk")
    application = AlfredDesktopApp(root)
    application._boot_pending = False
    yield application
    try:
        root.destroy()
    except tk.TclError:
        pass


def transcript_text(app):
    return app.transcript.get("1.0", "end-1c")


def finish(app):
    """Run the typewriter to completion without waiting on real timers."""
    for _ in range(2000):
        if not app._reveal:
            return
        app._reveal_tick()
    raise AssertionError("reveal never finished")


def test_window_builds_with_both_orbs_and_a_stage(app):
    assert app.orb is not None and app.stage is not None
    assert set(app._engine_buttons) == {"auto", "local", "cloud"}
    assert app.mode.get() == "auto"


def test_typewriter_reveals_the_whole_formatted_message(app):
    app._append_message("ALFRED", "## Title\n- **one**\n- two", "assistant", animate=True)
    assert app._reveal is not None and app._core_state == "speaking"
    assert app.transcript.tag_ranges("unrevealed")
    app._reveal_tick()
    app._reveal_tick()
    assert app.transcript.tag_ranges("cursor")
    finish(app)
    assert not app.transcript.tag_ranges("unrevealed")
    assert not app.transcript.tag_ranges("cursor")
    text = transcript_text(app)
    assert "Title" in text and "• one" in text and "• two" in text
    assert "▌" not in text and "**" not in text
    assert app._core_state == "idle"


def test_a_new_message_completes_the_one_still_typing(app):
    app._append_message("ALFRED", "first reply that is still typing", "assistant", animate=True)
    app._append_message("YOU", "second", "user")
    assert app._reveal is None
    assert "first reply that is still typing" in transcript_text(app)
    assert not app.transcript.tag_ranges("unrevealed")


def test_new_chat_cancels_a_running_reveal(app, monkeypatch):
    monkeypatch.setattr("ai_engine.local_ai.reset_conversation_history", lambda: None)
    app._append_message("ALFRED", "x" * 400, "assistant", animate=True)
    app._new_chat()
    assert app._reveal is None and app._reveal_job is None
    text = transcript_text(app)
    assert "New conversation started" in text and "xxxx" not in text


def test_responses_and_faults_flow_through_the_poller(app):
    app._sent_at = 0.0
    app._set_busy(True)
    app.messages.put(("route", "local"))
    app.messages.put(("response", "All systems nominal."))
    app._poll_messages()
    assert not app.busy and "LAST RESPONSE" in app.latency_text.get()
    finish(app)
    assert "All systems nominal." in transcript_text(app)

    app._set_busy(True)
    app.messages.put(("error", "ConnectionError: Ollama is not running"))
    app._poll_messages()
    assert app._core_state == "alert"
    assert "ConnectionError" in transcript_text(app)


def test_engine_selector_follows_the_mode_variable(app):
    app.mode.set("cloud")
    assert app._engine_buttons["cloud"].cget("bg") == app.ACCENT
    assert app._engine_buttons["auto"].cget("bg") != app.ACCENT
    app._select_engine("local")
    assert app.mode.get() == "local"
    assert "AI mode changed to LOCAL" in transcript_text(app)


def test_boot_sequence_prints_diagnostics_then_welcomes(app):
    app._diagnostics = [("MEMORY LINK", "2 RECORDS", "ok", 2),
                        ("LOCAL ENGINE", "OFFLINE", "warn", None)]
    app._boot_callbacks.append(lambda: None)
    app._run_boot_sequence()
    for _ in range(20):
        if not app._boot_running:
            break
        app._boot_step()
    text = transcript_text(app)
    assert "MEMORY LINK" in text and "[ OFFLINE ]" in text
    assert "1 SUBSYSTEM NEED" in text
    assert "Welcome back" in text
    finish(app)


def test_streamed_reply_is_replaced_by_the_formatted_one_once(app):
    app._sent_at = 0.0
    app._set_busy(True)
    for piece in ("Hello ", "**there**"):
        app.messages.put(("chunk", piece))
    app._poll_messages()
    assert app._stream_active and app._core_state == "speaking"
    assert "Hello **there**" in transcript_text(app)

    app.messages.put(("response", "Hello **there**"))
    app._poll_messages()
    assert not app._stream_active and not app._reveal
    text = transcript_text(app)
    assert text.count("Hello") == 1 and "**" not in text
    assert not app.busy and app._core_state == "idle"
