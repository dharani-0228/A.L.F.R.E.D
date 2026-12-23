from interface.desktop_ui import AlfredDesktopApp, draw_microphone_symbol


class RecordingCanvas:
    def __init__(self):
        self.calls = []

    def delete(self, tag):
        self.calls.append(("delete", tag))

    def create_oval(self, *args, **kwargs):
        self.calls.append(("oval", args, kwargs))

    def create_arc(self, *args, **kwargs):
        self.calls.append(("arc", args, kwargs))

    def create_line(self, *args, **kwargs):
        self.calls.append(("line", args, kwargs))


class FakeWidget:
    def __init__(self):
        self.manager = ""
        self.pack_options = None
        self.options = {}

    def winfo_manager(self):
        return self.manager

    def pack(self, **kwargs):
        self.manager = "pack"
        self.pack_options = kwargs

    def pack_forget(self):
        self.manager = ""

    def configure(self, **kwargs):
        self.options.update(kwargs)


def test_microphone_symbol_draws_a_visible_tagged_icon():
    canvas = RecordingCanvas()

    draw_microphone_symbol(canvas, 0, 0, 26, "#3de6ff", "#070e1a", "test_mic")

    assert canvas.calls[0] == ("delete", "test_mic")
    shapes = [call for call in canvas.calls if call[0] != "delete"]
    assert [call[0] for call in shapes] == ["oval", "oval", "arc", "line", "line"]
    assert all("test_mic" in call[2]["tags"] for call in shapes)


def test_voice_mode_shows_mic_on_orb_and_workspace():
    app = AlfredDesktopApp.__new__(AlfredDesktopApp)
    app._voice_enabled = True
    app._voice_state = "listening"
    app.ACCENT = "#3de6ff"
    app.AMBER = "#ffb02e"
    app.SIDEBAR = "#070e1a"
    app._orb_canvas = RecordingCanvas()
    app._voice_header = FakeWidget()
    app._voice_icon = RecordingCanvas()
    app._voice_label = FakeWidget()
    app._orb_button = object()

    app._refresh_voice_indicator()

    assert app._voice_header.manager == "pack"
    assert app._voice_header.pack_options["before"] is app._orb_button
    assert app._voice_label.options["text"] == "VOICE · LISTENING"
    assert any(call[0] == "oval" for call in app._orb_canvas.calls)
    assert any(call[0] == "oval" for call in app._voice_icon.calls)


def test_voice_indicator_hides_when_voice_mode_is_off():
    app = AlfredDesktopApp.__new__(AlfredDesktopApp)
    app._voice_enabled = False
    app._voice_state = "off"
    app.ACCENT = "#3de6ff"
    app.AMBER = "#ffb02e"
    app.SIDEBAR = "#070e1a"
    app._orb_canvas = RecordingCanvas()
    app._orb_canvas.create_oval(0, 0, 1, 1, tags=("old",))
    app._voice_header = FakeWidget()
    app._voice_icon = RecordingCanvas()
    app._voice_label = FakeWidget()

    app._refresh_voice_indicator()

    assert app._voice_header.manager == ""
    assert app._orb_canvas.calls[-1] == ("delete", "voice_indicator")
