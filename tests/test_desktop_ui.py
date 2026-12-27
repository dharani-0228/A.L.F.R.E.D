import queue

from interface.desktop_ui import AlfredDesktopApp, format_memory_records, format_screen_report, mode_notice


def test_format_screen_report_is_clean_and_includes_local_status():
    report = {
        "ocr": {
            "status": "ok", "word_count": 3, "line_count": 1,
            "lines": [{"left": 12, "top": 24, "text": "Save changes"}],
        },
        "window": {
            "status": "ok", "window": "Editor", "control_count": 1,
            "controls": [{"control_type": "Button", "name": "Save", "enabled": True}],
        },
        "icons": {
            "status": "ok", "templates_checked": 1,
            "matches": [{
                "template": "save.png", "confidence": 0.95,
                "center": {"x": 100, "y": 200},
            }],
        },
    }

    output = format_screen_report(report)

    assert "3 words across 1 line" in output
    assert "ACTIVE APPLICATION" in output
    assert "Editor" in output
    assert "save.png" in output
    assert "No screen content was sent to an AI service." in output
    assert "read-only inspection" in output
    assert "(12, 24)" not in output
    assert "enabled=True" not in output


def test_format_screen_report_hides_technical_errors():
    output = format_screen_report({
        "ocr": {"status": "error", "error": "Tesseract missing"},
        "window": {"status": "error", "error": "UIA unavailable"},
        "icons": {"status": "no_templates", "templates_checked": 0, "matches": []},
    })

    assert "couldn't read the screen text" in output
    assert "couldn't inspect the active application's controls" in output
    assert "No custom icon references have been added yet." in output
    assert "Tesseract missing" not in output
    assert "UIA unavailable" not in output


def test_format_memory_records_handles_empty_and_populated_records():
    assert format_memory_records([]) == "Your local memory is currently empty."

    output = format_memory_records([
        (7, "Use beginner-friendly explanations", "2026-12-19", "preference")
    ])

    assert "#7" in output
    assert "PREFERENCE" in output
    assert "beginner-friendly" in output


def test_open_file_command_is_not_misrouted_as_application(monkeypatch):
    app = object.__new__(AlfredDesktopApp)
    calls = []

    monkeypatch.setattr(
        "computer.file_access.open_file",
        lambda path: calls.append(("file", path)) or "Opening file.",
    )
    monkeypatch.setattr(
        "computer.app_discovery.open_discovered_application",
        lambda name: calls.append(("app", name)) or "Opening application.",
    )

    result = app._handle_command('open file "D:/Projects/report.txt"')

    assert result == "Opening file."
    assert calls == [("file", "D:/Projects/report.txt")]


def test_mode_command_queues_ui_change_without_touching_tk_from_worker():
    app = object.__new__(AlfredDesktopApp)
    app.messages = queue.Queue()

    result = app._handle_command("mode cloud", "auto")

    assert result == "CLOUD mode selected."
    assert app.messages.get_nowait() == ("mode", "cloud")


def test_mode_display_uses_mode_snapshot():
    app = object.__new__(AlfredDesktopApp)

    assert app._handle_command("mode", "local") == "Current AI mode: LOCAL."


def test_mode_notice_explains_local_and_cloud_routing():
    assert "Groq" in mode_notice("cloud")
    assert "not a guarantee" in mode_notice("auto")
    assert "Ollama" in mode_notice("local")

def test_cloud_mode_notice_explains_sensitive_prompt_local_routing():
    notice = mode_notice("cloud").casefold()
    assert "stay local" in notice
    assert "heuristic" in notice



def test_new_chat_clears_the_local_model_conversation():
    from ai_engine import local_ai

    local_ai.conversation_history[:] = [
        {"role": "user", "content": "old question"},
        {"role": "assistant", "content": "old answer"},
    ]

    class FakeTranscript:
        def configure(self, **_kwargs):
            pass

        def delete(self, *_args):
            pass

    class FakeInput:
        def focus_set(self):
            pass

    app = object.__new__(AlfredDesktopApp)
    app.busy = False
    app.transcript = FakeTranscript()
    app.input = FakeInput()
    app._append_message = lambda *_args, **_kwargs: None

    app._new_chat()

    assert local_ai.conversation_history == []



def test_blank_commands_prompt_for_missing_arguments():
    app = object.__new__(AlfredDesktopApp)
    assert "file name" in app._handle_command("find file").lower()
    assert "file name" in app._handle_command("search files").lower()
    assert "full path" in app._handle_command("read file").lower()
    assert "full path" in app._handle_command("open file").lower()
    assert "reference image" in app._handle_command("find icon").lower()
    assert "text" in app._handle_command("find text").lower()


def test_inspect_window_requires_a_title_or_active_window_command():
    app = object.__new__(AlfredDesktopApp)
    assert "exact window title" in app._handle_command("inspect window").lower()


def test_clicking_floating_orb_opens_the_full_workspace():
    app = object.__new__(AlfredDesktopApp)
    calls = []
    app._orb_drag_start = (20, 30, 40, 50)
    app._orb_drag_moved = False
    app._open_full_workspace = lambda action=None: calls.append(action)

    app._orb_release(None)

    assert calls == ["type"]
    assert app._orb_drag_start is None
    assert app._orb_drag_moved is False


def test_dragging_floating_orb_does_not_open_the_workspace():
    app = object.__new__(AlfredDesktopApp)
    calls = []
    app._orb_drag_start = (20, 30, 40, 50)
    app._orb_drag_moved = True
    app._open_full_workspace = lambda action=None: calls.append(action)

    app._orb_release(None)

    assert calls == []
    assert app._orb_drag_start is None


def test_orb_drag_keeps_the_borderless_window_on_screen():
    class FakeRoot:
        def __init__(self):
            self.geometries = []

        def winfo_screenwidth(self):
            return 1920

        def winfo_screenheight(self):
            return 1080

        def geometry(self, value):
            self.geometries.append(value)

    app = object.__new__(AlfredDesktopApp)
    app.root = FakeRoot()
    app._orb_drag_start = (100, 100, 1900, 1070)
    app._orb_drag_moved = False

    # A fast drag toward the bottom-right corner, well past the screen edge.
    app._orb_drag(type("Event", (), {"x_root": 100 + 5000, "y_root": 100 + 5000})())

    assert app.root.geometries[-1] == "88x88+1832+992"


def test_panel_drag_keeps_the_expanded_panel_on_screen():
    class FakeRoot:
        def __init__(self):
            self.geometries = []

        def winfo_screenwidth(self):
            return 1920

        def winfo_screenheight(self):
            return 1080

        def geometry(self, value):
            self.geometries.append(value)

    app = object.__new__(AlfredDesktopApp)
    app.root = FakeRoot()
    app._panel_drag_start = (100, 100, 10, 10)

    # A fast drag toward the top-left corner, well past the screen edge.
    app._panel_drag(type("Event", (), {"x_root": 100 - 5000, "y_root": 100 - 5000})())

    assert app.root.geometries[-1] == "380x470+0+0"


def test_formatted_body_hides_markdown_markers_and_styles_lists_and_code():
    class FakeTranscript:
        def __init__(self):
            self.inserted = []

        def insert(self, _where, content, tags):
            self.inserted.append((content, tags))

    app = object.__new__(AlfredDesktopApp)
    app.transcript = FakeTranscript()
    code_fence = chr(96) * 3
    formatted_reply = (
        "## Result\n"
        "- **Ready**\n"
        + code_fence + "python\n"
        + "print('hello')\n"
        + code_fence
    )
    app._insert_formatted_body(formatted_reply, ("assistant_body",))

    rendered = "".join(content for content, _tags in app.transcript.inserted)
    assert "##" not in rendered
    assert "**" not in rendered
    assert "• Ready" in rendered
    assert "print('hello')" in rendered
    assert any("code_block" in tags for _content, tags in app.transcript.inserted)


def test_hero_readout_is_compact_and_restores_state_caption():
    class FakeRoot:
        def __init__(self):
            self.callbacks = {}
            self.cancelled = []

        def after(self, _delay, callback):
            token = f"job-{len(self.callbacks) + 1}"
            self.callbacks[token] = callback
            return token

        def after_cancel(self, token):
            self.cancelled.append(token)

    class FakeStage:
        def __init__(self):
            self.caption = None

        def set_caption(self, text, level="ok"):
            self.caption = (text, level)

    app = object.__new__(AlfredDesktopApp)
    app.root = FakeRoot()
    app.stage = FakeStage()
    app._hero_caption_job = None
    app._core_state = "idle"

    app._show_hero_readout("ALFRED", "A detailed response " * 20)
    assert app.stage.caption[0].startswith("ALFRED  //  ")
    assert len(app.stage.caption[0]) <= 104
    assert app._hero_caption_job is not None

    app._restore_hero_readout()
    assert app.stage.caption[0] == app.CORE_CAPTIONS["idle"]
    assert app._hero_caption_job is None


def test_quit_app_destroys_the_root_window():
    class FakeRoot:
        destroyed = False

        def destroy(self):
            self.destroyed = True

    app = object.__new__(AlfredDesktopApp)
    app.root = FakeRoot()
    app._quit_app()
    assert app.root.destroyed is True


def test_floating_orb_opens_compact_panel_and_reuses_workspace():
    class FakeRoot:
        def __init__(self):
            self.calls = []
            self.x, self.y = 100, 120
            self.width, self.height = 76, 76

        def winfo_x(self):
            return self.x

        def winfo_y(self):
            return self.y

        def winfo_width(self):
            return self.width

        def winfo_height(self):
            return self.height

        def winfo_screenwidth(self):
            return 1920

        def winfo_screenheight(self):
            return 1080

        def wm_attributes(self, *args):
            self.calls.append(("wm_attributes", *args))

        def geometry(self, value):
            self.calls.append(("geometry", value))

        def minsize(self, width, height):
            self.calls.append(("minsize", width, height))

        def overrideredirect(self, value):
            self.calls.append(("overrideredirect", value))

        def lift(self):
            self.calls.append(("lift",))

        def focus_force(self):
            self.calls.append(("focus_force",))

        def after(self, _delay, callback):
            self.calls.append(("after",))
            callback()

    class FakeWidget:
        def __init__(self):
            self.calls = []

        def place_forget(self):
            self.calls.append(("place_forget",))

        def place(self, **kwargs):
            self.calls.append(("place", kwargs))

    class FakeInput:
        def focus_set(self):
            pass

    app = object.__new__(AlfredDesktopApp)
    app.root = FakeRoot()
    app._orb_canvas = FakeWidget()
    app._orb_panel = FakeWidget()
    app.input = FakeInput()
    app.orb_expanded = False
    app.workspace_open = False

    app._expand_orb()

    assert app.orb_expanded is True
    assert app.workspace_open is False
    assert any(call[0] == "geometry" and call[1].startswith("380x470") for call in app.root.calls)
    assert app._orb_panel.calls[-1] == ("place", {"x": 0, "y": 0, "width": 380, "height": 470})

    app._open_full_workspace("type")

    assert app.orb_expanded is False
    assert app.workspace_open is True
    assert ("place_forget",) in app._orb_panel.calls
    assert ("place_forget",) in app._orb_canvas.calls
    assert ("overrideredirect", False) in app.root.calls
    assert any(
        call[0] == "geometry" and call[1].startswith("1600x920")
        for call in app.root.calls
    )
    assert ("wm_attributes", "-topmost", False) in app.root.calls

    app.root.x, app.root.y = 200, 220
    app.root.width, app.root.height = 1180, 760
    app._collapse_to_orb()

    assert app.orb_expanded is False
    assert app.workspace_open is False
    assert ("overrideredirect", True) in app.root.calls
    assert any(call[0] == "geometry" and call[1].startswith("88x88") for call in app.root.calls)
    assert app._orb_canvas.calls[-1] == ("place", {"x": 0, "y": 0, "width": 88, "height": 88})


def test_workspace_disables_orb_transparency_and_restores_it():
    class FakeRoot:
        def __init__(self):
            self.calls = []

        def wm_attributes(self, *args):
            self.calls.append(args)

    app = object.__new__(AlfredDesktopApp)
    app.root = FakeRoot()
    app._set_orb_transparency(False)
    app._set_orb_transparency(True)
    assert app.root.calls == [
        ("-transparentcolor", ""),
        ("-transparentcolor", app.BACKGROUND),
    ]


def test_window_geometry_fits_small_display():
    class FakeRoot:
        def winfo_screenwidth(self):
            return 800

        def winfo_screenheight(self):
            return 600

        def geometry(self, value):
            self.value = value

    app = object.__new__(AlfredDesktopApp)
    app.root = FakeRoot()
    app._set_window_geometry(1100, 740)
    assert app.root.value == "776x552+12+12"


def test_hologram_uses_scaled_vector_primitives():
    class Canvas:
        def __init__(self):
            self.items = []

        def delete(self, tag):
            self.items.clear()

        def create_oval(self, *coords, **kwargs):
            self.items.append(("oval", coords))

        def create_arc(self, *coords, **kwargs):
            self.items.append(("arc", coords))

        def create_line(self, *coords, **kwargs):
            self.items.append(("line", coords))

    app = object.__new__(AlfredDesktopApp)
    small, large = Canvas(), Canvas()
    app._draw_hologram(small, 44, app.SIDEBAR)
    app._draw_hologram(large, 88, app.BACKGROUND)
    assert {kind for kind, _ in small.items} == {"oval", "arc", "line"}
    assert len(small.items) == len(large.items)
    for (_, a), (_, b) in zip(small.items, large.items):
        assert all(abs(x * 2 - y) < 0.001 for x, y in zip(a, b))


def test_command_rail_handles_resize():
    class Canvas:
        def __init__(self):
            self.lines = []

        def delete(self, tag):
            self.lines.clear()

        def create_line(self, *coords, **kwargs):
            self.lines.append(coords)

    app = object.__new__(AlfredDesktopApp)
    canvas = Canvas()
    app._draw_command_rail(canvas, 0)
    assert not canvas.lines
    app._draw_command_rail(canvas, 180)
    assert canvas.lines
    assert all(0 <= x <= 180 for line in canvas.lines for x in line[::2])


def test_list_apps_command_includes_registered_applications(monkeypatch):
    app = object.__new__(AlfredDesktopApp)
    monkeypatch.setattr(
        "computer.app_discovery.discover_all_applications",
        lambda: ["Calculator", "Notepad"],
    )

    result = app._handle_command("list apps")

    assert "Calculator" in result
    assert "Notepad" in result


def test_open_command_uses_shared_app_website_and_folder_resolver(monkeypatch):
    app = object.__new__(AlfredDesktopApp)
    calls = []
    monkeypatch.setattr(
        "computer.launch_targets.open_target",
        lambda name: calls.append(name) or f"Resolved {name}.",
    )

    result = app._handle_command("open whatsapp in web")

    assert result == "Resolved whatsapp in web."
    assert calls == ["whatsapp in web"]


def test_find_folder_command_uses_partial_folder_discovery(monkeypatch, tmp_path):
    app = object.__new__(AlfredDesktopApp)
    folder = tmp_path / "College Projects"
    monkeypatch.setattr(
        "computer.item_discovery.find_items",
        lambda query, **kwargs: [folder] if query == "projects" and kwargs.get("kind") == "folder" else [],
    )

    result = app._handle_command("find folder projects")

    assert str(folder) in result


def test_screen_related_chat_uses_local_ai_in_auto_mode(monkeypatch):
    import queue

    app = object.__new__(AlfredDesktopApp)
    app.messages = queue.Queue()
    app._handle_command = lambda *_args: None
    app._refresh_memory_count = lambda: None
    prompts = []

    monkeypatch.setattr(
        "computer.screen_context.is_screen_related_request", lambda _message: True
    )
    monkeypatch.setattr(
        "computer.screen_context.build_screen_context_prompt",
        lambda message, _report: "LOCAL CONTEXT: " + message,
    )
    monkeypatch.setattr(
        "computer.screen_understanding.understand_screen", lambda: {"window": {}}
    )
    monkeypatch.setattr(
        "ai_engine.ai_router.ask_ai",
        lambda prompt, **kwargs: prompts.append((prompt, kwargs["model"])) or "Answered locally.",
    )

    app._process_message("What is on this website?", "auto")

    assert prompts == [("LOCAL CONTEXT: What is on this website?", "local")]
    queued = []
    while not app.messages.empty():
        queued.append(app.messages.get_nowait())
    assert ("route", "local") in queued
    assert ("response", "Answered locally.") in queued


def test_screen_related_chat_does_not_capture_or_send_screen_in_cloud_mode(monkeypatch):
    import queue

    app = object.__new__(AlfredDesktopApp)
    app.messages = queue.Queue()
    app._handle_command = lambda *_args: None
    app._refresh_memory_count = lambda: None

    monkeypatch.setattr(
        "computer.screen_context.is_screen_related_request", lambda _message: True
    )
    monkeypatch.setattr(
        "computer.screen_understanding.understand_screen",
        lambda: (_ for _ in ()).throw(AssertionError("cloud mode must not capture the screen")),
    )

    app._process_message("What is on this website?", "cloud")

    queued = []
    while not app.messages.empty():
        queued.append(app.messages.get_nowait())
    assert ("route", "privacy") in queued
    assert any(kind == "response" and "keep screen content local" in message for kind, message in queued)
