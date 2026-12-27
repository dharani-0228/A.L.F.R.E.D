from core.command_processor import CommandResult, handle_command


def test_mode_change_is_a_presentation_neutral_action():
    result = handle_command("mode CLOUD", "auto")
    assert result == CommandResult("CLOUD mode selected.", action="mode", value="cloud")


def test_voice_commands_return_actions_for_each_frontend():
    for phrase in ("voice on", "start voice", "enable voice", "voice mode", "start voice mode", "enable voice mode"):
        assert handle_command(phrase).action == "voice_on"
    for phrase in ("voice off", "stop voice", "disable voice", "stop voice mode", "disable voice mode", "keyboard mode"):
        assert handle_command(phrase).action == "voice_off"


def test_exit_is_shared_by_terminal_and_gui():
    result = handle_command("exit")
    assert result.action == "exit"
    assert result.text == "Goodbye!"


def test_unknown_text_is_left_for_ai():
    assert handle_command("Explain how a CPU works") is None


def test_app_discovery_can_be_injected_for_both_frontends():
    result = handle_command(
        "list apps",
        services={"discover_all_applications": lambda: ["Calculator", "Notepad"]},
    )
    assert "Calculator" in result.text
    assert "Notepad" in result.text


def test_memory_command_validation_is_shared():
    assert "category" in handle_command("remember project").text.lower()
    assert "information" in handle_command("remember project: ").text.lower()


def test_empty_file_and_screen_commands_do_not_fall_through_to_ai():
    cases = {
        "find file": "file name",
        "read file": "full path",
        "open file": "full path",
        "find icon": "reference image",
        "find text": "text",
    }
    for command, expected in cases.items():
        result = handle_command(command)
        assert result is not None
        assert expected in result.text.lower()


def test_unexpected_command_service_error_is_reported_not_raised():
    result = handle_command(
        "list apps",
        services={
            "discover_all_applications": lambda: (_ for _ in ()).throw(
                RuntimeError("device failure")
            )
        },
    )
    assert result is not None
    assert "RuntimeError" in result.text
    assert "failed" in result.text.lower()


def test_polite_voice_open_commands_are_normalised_and_executed():
    opened = []
    for phrase in (
        "please open the calculator",
        "Could you open my downloads folder please?",
        "Hey ALFRED, launch the visual studio code app",
        "start up notepad for me",
    ):
        result = handle_command(
            phrase,
            services={"open_target": lambda target: opened.append(target) or f"Opening {target}."},
        )
        assert result is not None
        assert result.text.startswith("Opening ")
    assert opened == [
        "calculator",
        "downloads folder",
        "visual studio code",
        "notepad",
    ]


def test_open_command_requires_a_target():
    assert "specify" in handle_command("please open").text.lower()


def test_keyboard_and_spoken_open_phrases_reach_the_same_launch_service():
    requests = [
        "open calculator",
        "Hey ALFRED, could you open the calculator please?",
        "please launch my visual studio code app for me",
        "start up Notepad, thanks",
    ]
    opened = []
    results = [
        handle_command(
            phrase,
            services={
                "open_target": lambda target: opened.append(target) or f"Opening {target}."
            },
        )
        for phrase in requests
    ]
    assert all(result is not None for result in results)
    assert opened == [
        "calculator",
        "calculator",
        "visual studio code",
        "Notepad",
    ]


def test_spoken_open_command_with_no_target_stays_a_command():
    result = handle_command("Hey ALFRED, could you open please?")
    assert result is not None
    assert "specify" in result.text.lower()



def test_close_commands_use_the_shared_close_target_service():
    requests = [
        "close calculator",
        "Hey ALFRED, could you close the calculator please?",
        "please quit my downloads folder for me",
        "shut down Notepad, thanks",
    ]
    closed = []
    results = [
        handle_command(
            phrase,
            services={
                "close_target": lambda target: closed.append(target) or f"Closing {target}."
            },
        )
        for phrase in requests
    ]
    assert all(result is not None for result in results)
    assert closed == [
        "calculator",
        "calculator",
        "downloads folder",
        "Notepad",
    ]


def test_close_command_without_target_stays_a_command():
    result = handle_command("Hey ALFRED, could you close please?")
    assert result is not None
    assert "specify" in result.text.lower()


def test_close_command_service_failure_is_reported_not_raised():
    result = handle_command(
        "close calculator",
        services={
            "close_target": lambda _target: (_ for _ in ()).throw(
                RuntimeError("window unavailable")
            )
        },
    )
    assert result is not None
    assert "RuntimeError" in result.text
    assert "failed" in result.text.lower()



def test_forget_requires_explicit_confirmation(monkeypatch):
    from memory import long_term_memory

    deleted = []
    monkeypatch.setattr(
        long_term_memory,
        "get_memories",
        lambda: [(17, "Old preference", "2026-12-27", "preference")],
    )
    monkeypatch.setattr(
        long_term_memory,
        "delete_memory",
        lambda memory_id: deleted.append(memory_id) or True,
    )

    request = handle_command("forget: 17")
    assert "confirm forget: 17" in request.text
    assert deleted == []

    cancelled = handle_command("cancel forget")
    assert "cancelled" in cancelled.text.casefold()
    assert deleted == []

    confirmation = handle_command("confirm forget: 17")
    assert confirmation.text == "Memory deleted successfully."
    assert deleted == [17]


def test_forget_rejects_invalid_or_nonexistent_memory_ids(monkeypatch):
    from memory import long_term_memory

    monkeypatch.setattr(long_term_memory, "get_memories", lambda: [])
    assert "valid memory ID" in handle_command("forget: nope").text
    assert "positive" in handle_command("forget: 0").text
    assert "not found" in handle_command("forget: 17").text.casefold()

    deleted = []
    monkeypatch.setattr(
        long_term_memory,
        "delete_memory",
        lambda memory_id: deleted.append(memory_id) or True,
    )
    assert "valid memory ID" in handle_command("confirm forget: nope").text
    assert "positive" in handle_command("confirm forget: -1").text
    assert deleted == []
