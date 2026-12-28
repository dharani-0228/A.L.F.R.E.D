"""Native Tkinter desktop interface for ALFRED, styled as a JARVIS-like HUD.

The interface uses only Python's standard library. Long-running AI and
computer-inspection work runs in a worker thread so the window stays responsive.
The visual building blocks (animated orb core, HUD frames, telemetry stage and
fonts) live in ``interface/hud.py``.
"""

from __future__ import annotations

import datetime
import logging
import math
import queue
import re
import sys
import threading
import time

from interface.hud import PALETTE, HudFrame, HudStage, OrbCore, mix, resolve_fonts
from interface.telemetry import SystemTelemetry, format_uptime
from core.assistant_service import respond_to_message
from core.command_processor import handle_command


def mode_notice(mode: str) -> str:
    """Explain where prompts are processed in each routing mode."""
    if mode == "cloud":
        return (
            "Cloud mode uses Groq for eligible prompts. Detected sensitive prompts "
            "stay local, but privacy detection is heuristic; do not include data "
            "you cannot send to a cloud service."
        )
    if mode == "auto":
        return (
            "Auto mode keeps detected sensitive prompts local and may route "
            "eligible complex or current-information prompts to Groq. "
            "Privacy detection is heuristic, not a guarantee."
        )
    return "Local mode uses NVIDIA Nemotron through Ollama on this computer."


def draw_microphone_symbol(canvas, x, y, size, color, background, tag):
    """Draw a high-contrast microphone symbol using Tk canvas primitives."""
    canvas.delete(tag)
    scale = float(size) / 24.0
    def p(value):
        return value * scale
    width = max(1, 1.5 * scale)
    tags = tag
    canvas.create_oval(
        x, y, x + size, y + size, fill=background,
        outline=color, width=width, tags=tags,
    )
    canvas.create_oval(
        x + p(9), y + p(4), x + p(15), y + p(14),
        fill=color, outline=color, tags=tags,
    )
    canvas.create_arc(
        x + p(5), y + p(7), x + p(19), y + p(20),
        start=205, extent=130, style="arc", outline=color,
        width=width, tags=tags,
    )
    canvas.create_line(
        x + p(12), y + p(18), x + p(12), y + p(20),
        fill=color, width=width, tags=tags,
    )
    canvas.create_line(
        x + p(8), y + p(20), x + p(16), y + p(20),
        fill=color, width=width, tags=tags,
    )


def format_screen_report(report: dict) -> str:
    """Present local screen-understanding results in a concise, friendly format."""
    ocr = report.get("ocr", {})
    window = report.get("window", {})
    icons = report.get("icons", {})

    sections = [
        "Here's what I can see on your screen:",
        "",
        "SCREEN TEXT",
    ]

    if ocr.get("status") == "ok":
        sections.append(
            f"I can read {ocr.get('word_count', 0)} words across "
            f"{ocr.get('line_count', 0)} line{'s' if ocr.get('line_count', 0) != 1 else ''}."
        )
    elif ocr.get("status") == "empty":
        sections.append("I captured the screen, but couldn't find readable text.")
    else:
        sections.append("I couldn't read the screen text just now. The OCR component needs attention.")

    if window.get("status") == "ok":
        title = window.get("window") or "Untitled application"
        sections.extend(["", "ACTIVE APPLICATION", title])
        count = window.get("control_count", 0)
        sections.append(
            f"I can inspect {count} interface control{'s' if count != 1 else ''} in this window."
        )
    else:
        sections.extend([
            "",
            "ACTIVE APPLICATION",
            "I couldn't inspect the active application's controls just now.",
        ])

    sections.extend(["", "VISUAL RECOGNITION"])
    if icons.get("status") == "no_templates":
        sections.append("No custom icon references have been added yet.")
    elif icons.get("status") in ("ok", "partial"):
        matches = icons.get("matches", [])
        if matches:
            sections.append(
                "I recognised: " + ", ".join(
                    str(match.get("template", "unknown icon")) for match in matches[:5]
                ) + "."
            )
        else:
            sections.append("Screen capture is ready; no known icons were recognised.")
    else:
        sections.append("Visual recognition is currently unavailable.")

    sections.extend([
        "",
        "Privacy: screen inspection was performed locally. No screen content was sent to an AI service.",
        "This was a read-only inspection; I didn't click or change anything.",
    ])
    return "\n".join(sections)

def format_memory_records(records) -> str:
    """Format stored memories without changing them."""
    if not records:
        return "Your local memory is currently empty."
    lines = ["YOUR SAVED MEMORIES"]
    for record in records:
        memory_id, information, _created_at, category = record
        lines.append(f"#{memory_id} · {category.upper()}\n{information}")
    return "\n\n".join(lines)


class AlfredDesktopApp:
    """ALFRED's native desktop chat and quick-action window."""

    BACKGROUND = PALETTE.background
    SIDEBAR = PALETTE.nav
    PANEL = PALETTE.panel
    PANEL_LIGHT = PALETTE.panel_light
    TEXT = PALETTE.text
    MUTED = PALETTE.muted
    ACCENT = PALETTE.accent
    ACCENT_DARK = PALETTE.accent_dark
    BORDER = PALETTE.line
    AMBER = PALETTE.amber

    CORE_CAPTIONS = {
        "boot": "Initialising",
        "idle": "Standby",
        "listening": "Listening",
        "thinking": "Processing",
        "speaking": "Responding",
        "alert": "Attention",
    }

    def __init__(self, root):
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.fonts = resolve_fonts(root)
        self.telemetry = SystemTelemetry()
        self.mode = tk.StringVar(value="auto")
        self.status = tk.StringVar(value="READY · LOCAL + CLOUD ROUTING")
        self.clock_text = tk.StringVar(value="--:--:--")
        self.date_text = tk.StringVar(value="")
        self.latency_text = tk.StringVar(value="")
        self.compose_text = tk.StringVar(value="MESSAGE ALFRED")
        self.panel_stats = tk.StringVar(value="CPU --   ·   RAM --")
        self.messages = queue.Queue()
        self.busy = False
        self._voice_enabled = False
        self._voice_stop = threading.Event()
        self._voice_pause = threading.Event()
        self._voice_thread = None
        self._voice_state = "off"
        self._speech_active = False
        self._barge_in_window = False
        self._pending_voice_command = None
        self._closing = False
        self.zoom_level = 1.0
        self._zoom_fonts = {}
        self._zoom_base_sizes = {}
        self._zoom_original_widget_fonts = {}
        self._zoom_original_tag_fonts = {}

        self._core_state = "idle"
        self._boot_pending = True
        self._boot_running = False
        self._boot_callbacks = []
        self._diagnostics = None
        self._boot_waits = 0
        self._reveal = None
        self._reveal_job = None
        self._stream_active = False
        self._alert_job = None
        self._sent_at = None
        self._last_frame = time.perf_counter()
        self._anim_clock = 0.0
        self._caption_dots = -1
        self._memory_count = None
        self.orb = None
        self.stage = None
        self._system_log_widget = None
        self._recent_activity_widget = None
        self._service_widgets = {}
        self._metric_widgets = {}
        self._session_activity_label = None
        self._session_actions = 0
        self._activity_rows = []

        root.title("ALFRED — Personal AI")
        root.geometry("88x88+80+120")
        root.minsize(1, 1)
        root.configure(bg=self.BACKGROUND)
        self._configure_styles()
        self._build_layout()
        self._setup_floating_orb()
        self._bind_zoom_shortcuts()
        self._start_background_diagnostics()
        self._slow_tick()
        self._animate()
        self._poll_messages()
        self.input.focus_set()

    # ------------------------------------------------------------------
    # Core state, animation and telemetry
    # ------------------------------------------------------------------
    def _set_core_state(self, state):
        """Drive both orbs, the stage caption and the quick panel together."""
        self._core_state = state
        self._caption_dots = -1
        for target in (getattr(self, "orb", None), getattr(self, "stage", None)):
            if target is not None:
                target.set_state(state)
        stage = getattr(self, "stage", None)
        if stage is not None:
            stage.set_caption(
                self.CORE_CAPTIONS.get(state, state),
                "warn" if state == "alert" else "ok",
            )
        label = getattr(self, "_panel_status", None)
        if label is not None:
            label.configure(
                text=f"{self.CORE_CAPTIONS.get(state, state).upper()}",
                fg=self.AMBER if state == "alert" else self.ACCENT,
            )

        # Mirror the live state on the five-step command-centre track.
        active_step = {
            "idle": "standby",
            "listening": "listen",
            "thinking": "think",
            "speaking": "speak",
            "alert": "act",
            "boot": "standby",
        }.get(state, "standby")
        for key, widget in getattr(self, "_state_track_labels", {}).items():
            is_active = key == active_step
            widget.configure(
                fg=self.AMBER if state == "alert" and is_active
                else self.ACCENT if is_active else self.MUTED
            )

    def _settle_core_state(self):
        """Return to the resting state that matches what the person is doing."""
        if getattr(self, "busy", False):
            self._set_core_state("thinking")
        elif getattr(self, "_reveal", None):
            self._set_core_state("speaking")
        elif self._input_has_text():
            self._set_core_state("listening")
        else:
            self._set_core_state("idle")

    def _input_has_text(self):
        try:
            return bool(self.input.get().strip())
        except Exception:
            return False

    def _input_activity(self, _event=None):
        """Typing puts the core into its attentive 'listening' state."""
        if self._core_state in ("idle", "listening"):
            self._set_core_state("listening" if self._input_has_text() else "idle")

    def _flash_alert(self, milliseconds=2600):
        self._set_core_state("alert")
        if self._alert_job is not None:
            self.root.after_cancel(self._alert_job)
        self._alert_job = self.root.after(milliseconds, self._end_alert)

    def _end_alert(self):
        self._alert_job = None
        if self._core_state == "alert":
            self._settle_core_state()

    def _animate(self):
        """Advance the visible orb about 30 times a second."""
        now = time.perf_counter()
        dt = now - self._last_frame
        self._last_frame = now
        self._anim_clock += dt
        try:
            minimised = self.root.state() == "iconic"
        except Exception:
            minimised = False
        if not minimised:
            if self.workspace_open:
                if self.stage is not None:
                    self.stage.tick(dt)
                self._animate_rail()
                if self._core_state == "thinking":
                    dots = int(self._anim_clock * 3) % 4
                    if dots != self._caption_dots:
                        self._caption_dots = dots
                        self.stage.set_caption("Processing" + "." * dots)
                        self.compose_text.set("PROCESSING" + " ·" * dots)
            elif self.orb is not None:
                self.orb.tick(dt)
        self.root.after(33, self._animate)

    def _animate_rail(self):
        rail = getattr(self, "_rail", None)
        item = getattr(self, "_rail_sweep", None)
        if rail is None or item is None:
            return
        width = max(1, rail.winfo_width())
        x = (self._anim_clock * 240) % (width + 200) - 100
        x0, x1 = max(0, x), min(width, x + 90)
        rail.coords(item, x0, 4, x1, 4) if x1 > x0 else rail.coords(item, 0, 0, 0, 0)

    def _slow_tick(self):
        """Once a second: clock, CPU/RAM/disk and uptime."""
        now = datetime.datetime.now()
        self.clock_text.set(now.strftime("%H:%M:%S"))
        self.date_text.set(now.strftime("%a %d %b %Y").upper())
        cpu = self.telemetry.cpu_percent()
        ram = self.telemetry.ram_percent()
        # Disk usage barely changes, so sample it every 30 seconds only.
        self._disk_age = getattr(self, "_disk_age", 30) + 1
        if self._disk_age >= 30:
            self._disk_age = 0
            self._disk = self.telemetry.disk_percent()
        disk = self._disk
        if self.stage is not None:
            self.stage.set_metrics(cpu, ram, disk)
            self.stage.set_info(uptime=format_uptime(self.telemetry.uptime()))
        def fmt(value):
            return "--" if value is None else f"{value:.0f}%"
        self.panel_stats.set(f"CPU {fmt(cpu)}   ·   RAM {fmt(ram)}")
        for key, value in (("cpu", cpu), ("ram", ram), ("disk", disk)):
            widget = self._metric_widgets.get(key)
            if widget is not None:
                widget.configure(text=fmt(value))
        self.root.after(1000, self._slow_tick)

    def _record_activity(self, label, detail, level="info"):
        """Update system log and recent activity from actual ALFRED events."""
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        label = str(label)[:26]
        detail = str(detail).replace("\n", " ")[:120]
        self._activity_rows.append((timestamp, label, detail, level))
        self._activity_rows = self._activity_rows[-48:]

        if label == "INPUT":
            self._session_actions += 1
            if self._session_activity_label is not None:
                self._session_activity_label.configure(
                    text=str(self._session_actions)
                )
        elif label == "ROUTE":
            route_label = getattr(self, "_route_status_label", None)
            route_detail = getattr(self, "_route_description_label", None)
            if route_label is not None:
                route_label.configure(text=detail.upper()[:24])
            if route_detail is not None:
                route_detail.configure(text=f"Updated {timestamp}")

        for widget, recent in (
            (self._system_log_widget, False),
            (self._recent_activity_widget, True),
        ):
            if widget is None:
                continue
            widget.configure(state="normal")
            widget.delete("1.0", "end")
            for row_time, row_label, row_detail, row_level in self._activity_rows:
                if recent:
                    widget.insert("end", row_time + "  ", "recent_time")
                    widget.insert("end", row_label + "  ", "recent_label")
                    widget.insert("end", row_detail + "\n")
                else:
                    tag = "log_warn" if row_level in ("warn", "error") else "log_ok"
                    widget.insert("end", row_time + "  ", "log_time")
                    widget.insert("end", row_label + "  ", tag)
                    widget.insert("end", row_detail + "\n")
            widget.configure(state="disabled")
            widget.see("end")

    def _update_service_status(self, label, status, level="ok"):
        """Display the real result of one startup subsystem check."""
        key = str(label).upper()
        widget = self._service_widgets.get(key)
        if widget is None:
            return
        color = self.AMBER if level == "warn" else self.ACCENT
        widget.configure(text=str(status), fg=color)

    def _start_background_diagnostics(self, local_retries=1):
        def work():
            try:
                from interface.diagnostics import run_diagnostics
                results = run_diagnostics(local_retries=local_retries)
            except Exception:
                results = []
            self.messages.put(("diagnostics", results))

        threading.Thread(target=work, daemon=True).start()

    def _refresh_memory_count(self):
        """Worker-thread helper: report how many long-term memories exist."""
        try:
            from memory.long_term_memory import get_memories
            self.messages.put(("memory_count", len(get_memories())))
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Boot sequence
    # ------------------------------------------------------------------
    def _run_boot_sequence(self):
        """Type a real diagnostics log into the transcript when first opened."""
        if self._diagnostics is None and self._boot_waits < 30:
            self._boot_waits += 1
            self.root.after(150, self._run_boot_sequence)
            return
        self._boot_running = True
        self._set_core_state("boot")
        rows = [("ARC CORE", "ONLINE", "ok")]
        for label, status, level, _extra in (self._diagnostics or []):
            rows.append((label, status, level))
        rows.append(("ENGINE ROUTER", self.mode.get().upper(), "ok"))
        rows.append(("PRIVACY GUARD", "ACTIVE", "ok"))
        self._boot_rows = rows
        self._boot_index = 0
        self._boot_step()

    def _boot_step(self):
        t = self.transcript
        if self._boot_index < len(self._boot_rows):
            label, status, level = self._boot_rows[self._boot_index]
            self._boot_index += 1
            t.configure(state="normal")
            t.insert("end", "› " + (label + " ").ljust(30, ".") + " ", "boot_line")
            t.insert("end", f"[ {status} ]\n",
                     "boot_warn" if level == "warn" else "boot_ok")
            t.configure(state="disabled")
            t.see("end")
            self.root.after(240, self._boot_step)
            return
        warnings = sum(1 for _l, _s, level in self._boot_rows if level == "warn")
        t.configure(state="normal")
        if warnings:
            t.insert("end", f"› {warnings} SUBSYSTEM{'S' if warnings != 1 else ''} "
                            "NEED ATTENTION · CORE FULLY OPERATIONAL FOR COMMANDS\n\n",
                     "boot_warn")
        else:
            t.insert("end", "› ALL SYSTEMS NOMINAL\n\n", "boot_ok")
        t.configure(state="disabled")
        self._boot_running = False
        self._settle_core_state()
        self._append_message(
            "ALFRED  /  ONLINE",
            "Welcome back. What shall we work on today?",
            "assistant", animate=True,
        )
        callbacks, self._boot_callbacks = self._boot_callbacks, []
        for callback in callbacks:
            self.root.after(900, callback)
        # Keep speaker-verified voice listening available from startup, including while
        # the user works with the compact orb or another application.
        self.root.after(1200, lambda: self._start_voice_mode(announce=False))

    # ------------------------------------------------------------------
    # Floating orb and quick panel
    # ------------------------------------------------------------------
    @staticmethod
    def _draw_hologram(canvas, size, background):
        """Draw a miniature blue dotted holographic energy sphere.

        Geometry is proportional to size so the glyph is crisp in quick
        panels and does not introduce a head/avatar silhouette.
        """
        canvas.delete("all")
        scale = float(size) / 88.0

        def xy(*values):
            return tuple(value * scale for value in values)

        width = max(1, scale)
        # Orbital guide and rotating energy paths.
        canvas.create_oval(*xy(8, 5, 80, 77), outline="#1B7890", width=width)
        canvas.create_arc(
            *xy(11, 8, 77, 74), start=205, extent=135,
            style="arc", outline="#39D7E8", width=width,
        )
        canvas.create_arc(
            *xy(11, 8, 77, 74), start=25, extent=135,
            style="arc", outline="#39D7E8", width=width,
        )
        canvas.create_oval(
            *xy(19, 18, 69, 68), outline="#8CECF3", width=width
        )
        canvas.create_arc(
            *xy(20, 20, 68, 66), start=200, extent=145,
            style="arc", outline="#39D7E8", width=max(1, 1.4 * scale),
        )
        # The compact symbol keeps a thin lower calibration arc.
        canvas.create_oval(
            *xy(12, 58, 76, 75), outline="#39D7E8",
            width=max(1, 1.8 * scale),
        )
        canvas.create_oval(
            *xy(20, 60, 68, 71), outline="#8CECF3", width=width
        )
        # Nested circles create a glass-like blue holographic sphere.
        for bounds, colour in (
            ((28, 17, 60, 49), "#0d3a52"),
            ((31, 19, 57, 45), "#258eff"),
            ((34, 21, 54, 41), "#8be7ff"),
            ((37, 23, 51, 37), "#e9fdff"),
        ):
            canvas.create_oval(*xy(*bounds), fill=colour, outline="")
        canvas.create_oval(*xy(37, 22, 42, 27), fill="#ffffff", outline="")
        # Calibration ticks around the projection perimeter.
        for index in range(16):
            angle = math.tau * index / 16
            x0, y0 = 44 + math.cos(angle) * 35, 41 + math.sin(angle) * 35
            x1, y1 = 44 + math.cos(angle) * 38, 41 + math.sin(angle) * 38
            canvas.create_line(
                *xy(x0, y0, x1, y1),
                fill="#8CECF3" if index % 4 == 0 else "#1B7890",
                width=width,
            )

    def _setup_floating_orb(self):
        """Create a small, draggable orb and its matching quick-action surface."""
        self.orb_expanded = False
        self.workspace_open = False
        self._orb_drag_start = None
        self._orb_drag_moved = False
        # The panel is created first so the orb canvas stacks above it when
        # the panel opens and the orb docks into the header.
        self._orb_panel = self.tk.Frame(
            self.root, bg=self.PANEL, highlightthickness=0,
        )
        self._orb_canvas = self.tk.Canvas(
            self.root, width=88, height=88, bg=self.BACKGROUND,
            highlightthickness=0, bd=0,
        )
        self.orb = OrbCore(
            self._orb_canvas, 44, 44, 43, background=self.BACKGROUND,
            compact=True, tag="floatorb",
        )
        try:
            self.root.wm_attributes("-transparentcolor", self.BACKGROUND)
        except self.tk.TclError:
            pass
        self.root.wm_attributes("-topmost", True)
        self.root.overrideredirect(True)
        self.root.protocol("WM_DELETE_WINDOW", self._quit_app)
        self._build_orb_panel()
        self._orb_canvas.place(x=0, y=0, width=88, height=88)
        self._orb_canvas.bind("<ButtonPress-1>", self._orb_press)
        self._orb_canvas.bind("<B1-Motion>", self._orb_drag)
        self._orb_canvas.bind("<ButtonRelease-1>", self._orb_release)
        self._orb_menu = self.tk.Menu(
            self.root,
            tearoff=0,
            bg=self.PANEL,
            fg=self.TEXT,
            activebackground=self.ACCENT_DARK,
            activeforeground=self.TEXT,
            bd=0,
            relief="flat",
        )
        self._orb_menu.add_command(label="Expand orb", command=self._expand_orb)
        self._orb_menu.add_command(
            label="Open full workspace",
            command=lambda: self._open_full_workspace("type"),
        )
        self._orb_menu.add_separator()
        self._orb_menu.add_command(label="Exit ALFRED", command=self._quit_app)
        self._orb_canvas.bind("<Button-3>", self._show_orb_menu)
        self._refresh_voice_indicator()

    def _set_voice_state(self, state):
        """Update the voice state and its compact microphone indicator."""
        self._voice_state = state
        self._refresh_voice_indicator()

    def _refresh_voice_indicator(self):
        """Update both the compact-orb badge and full-workspace mic status."""
        enabled = bool(getattr(self, "_voice_enabled", False))
        state = getattr(self, "_voice_state", "listening")
        color = self.AMBER if state == "processing" else (
            PALETTE.accent_soft if state == "speaking" else self.ACCENT
        )

        # The small orb remains recognisable while collapsed.
        canvas = getattr(self, "_orb_canvas", None)
        if canvas is not None:
            canvas.delete("voice_indicator")
            if enabled:
                draw_microphone_symbol(
                    canvas, 61, 3, 25, color, self.PANEL, "voice_indicator"
                )

        # The main workspace hides the orb canvas, so expose the same state
        # beside the clock and ORB control instead.
        header = getattr(self, "_voice_header", None)
        if header is None:
            return
        if not enabled:
            header.pack_forget()
            return

        if not header.winfo_manager():
            header.pack(
                side="right", before=self._orb_button, padx=(0, 12)
            )
        icon = getattr(self, "_voice_icon", None)
        if icon is not None:
            draw_microphone_symbol(
                icon, 0, 0, 26, color, self.SIDEBAR, "workspace_voice_icon"
            )
        label = getattr(self, "_voice_label", None)
        if label is not None:
            state_label = {
                "listening": "VOICE · LISTENING",
                "processing": "VOICE · PROCESSING",
                "speaking": "VOICE · SPEAKING",
            }.get(state, "VOICE · ACTIVE")
            label.configure(text=state_label, fg=color)

    def _hud_card(self, parent, x, y, width, height, title, detail, command):
        """A clickable HUD tile for the quick panel."""
        F = self.fonts
        card = HudFrame(self.tk, parent, PALETTE, chamfer=10, pad=6)
        card.place(x=x, y=y, width=width, height=height)
        name = self.tk.Label(card.body, text=title.upper(), bg=self.PANEL,
                             fg=self.TEXT, font=F.l(12), anchor="w")
        name.place(x=10, y=8)
        sub = self.tk.Label(card.body, text=detail, bg=self.PANEL, fg=self.MUTED,
                            font=F.l(8), anchor="w")
        sub.place(x=10, y=34)
        widgets = (card.outer, card.canvas, card.body, name, sub)

        def enter(_event):
            name.configure(fg=self.ACCENT)
            card.body.configure(bg=self.PANEL_LIGHT)
            for label in (name, sub):
                label.configure(bg=self.PANEL_LIGHT)

        def leave(_event):
            name.configure(fg=self.TEXT)
            card.body.configure(bg=self.PANEL)
            for label in (name, sub):
                label.configure(bg=self.PANEL)

        for widget in widgets:
            widget.bind("<Enter>", enter)
            widget.bind("<Leave>", leave)
            widget.bind("<Button-1>", lambda _e: command())
            widget.configure(cursor="hand2")
        return card

    def _build_orb_panel(self):
        """Build the quick-launch panel that docks beside the orb."""
        tk, F = self.tk, self.fonts
        self._orb_panel.configure(bg=self.BACKGROUND)

        header = HudFrame(tk, self._orb_panel, PALETTE, chamfer=14, pad=6)
        header.place(x=44, y=18, width=328, height=84)
        tk.Label(header.body, text="ALFRED", bg=self.PANEL, fg=self.TEXT,
                 font=F.d(16, True)).place(x=58, y=8)
        self._panel_status = tk.Label(
            header.body, text="STANDBY", bg=self.PANEL, fg=self.ACCENT,
            font=F.l(10))
        self._panel_status.place(x=60, y=40)
        close = tk.Button(
            header.body, text="×", command=self._collapse_to_orb,
            bg=self.PANEL, fg=self.MUTED, activebackground=self.PANEL_LIGHT,
            activeforeground=self.ACCENT, relief="flat", bd=0,
            highlightthickness=0, font=F.l(16), cursor="hand2")
        close.place(x=262, y=4, width=34, height=30)

        tk.Label(
            self._orb_panel, text="01  /  QUICK COMMANDS",
            bg=self.BACKGROUND, fg=self.MUTED, font=F.l(9),
        ).place(x=24, y=116)

        actions = (
            ("Type a message", "CHAT WITH ALFRED", lambda: self._open_full_workspace("type")),
            ("Screen scan", "UNDERSTAND YOUR DESKTOP", lambda: self._open_full_workspace("desktop")),
            ("Find a file", "SEARCH YOUR FILES", lambda: self._open_full_workspace("files")),
            ("Settings", "ENGINE & PREFERENCES", lambda: self._open_full_workspace("settings")),
        )
        positions = ((22, 140), (202, 140), (22, 234), (202, 234))
        for (label, detail, command), (x, y) in zip(actions, positions):
            self._hud_card(self._orb_panel, x, y, 156, 88, label, detail, command)

        tk.Label(
            self._orb_panel, textvariable=self.panel_stats, bg=self.BACKGROUND,
            fg=self.ACCENT, font=F.m(10),
        ).place(x=24, y=336)

        exit_button = tk.Button(
            self._orb_panel, text="EXIT ALFRED", command=self._quit_app,
            anchor="w", bg=self.PANEL, fg=mix(self.AMBER, "#ff6b6b", 0.5),
            activebackground=self.PANEL_LIGHT, activeforeground=self.TEXT,
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground=self.BORDER, font=F.l(11), padx=14,
            cursor="hand2")
        exit_button.place(x=22, y=364, width=336, height=38)

        tk.Label(
            self._orb_panel, text="CORE LINK  /  RIGHT-CLICK THE ORB FOR OPTIONS",
            bg=self.BACKGROUND, fg=self.MUTED, font=F.l(8),
        ).place(x=24, y=424)

        self._panel_drag_start = None
        draggable = [header.outer, header.canvas, header.body,
                     *header.body.winfo_children()]
        for widget in draggable:
            if widget is close:
                continue
            widget.bind("<ButtonPress-1>", self._panel_press)
            widget.bind("<B1-Motion>", self._panel_drag)

    # ------------------------------------------------------------------
    # Orb dragging, window geometry and zoom (unchanged behaviour)
    # ------------------------------------------------------------------
    def _panel_press(self, event):
        self._panel_drag_start = (
            event.x_root, event.y_root, self.root.winfo_x(), self.root.winfo_y()
        )

    def _panel_drag(self, event):
        if self._panel_drag_start is None:
            return
        start_x, start_y, window_x, window_y = self._panel_drag_start
        dx = event.x_root - start_x
        dy = event.y_root - start_y
        x, y = self._clamp_window_position(380, 470, window_x + dx, window_y + dy)
        self.root.geometry(f"380x470{x:+d}{y:+d}")

    def _orb_press(self, event):
        self._orb_drag_start = (
            event.x_root, event.y_root, self.root.winfo_x(), self.root.winfo_y()
        )
        self._orb_drag_moved = False

    def _orb_drag(self, event):
        if self._orb_drag_start is None:
            return
        start_x, start_y, window_x, window_y = self._orb_drag_start
        dx = event.x_root - start_x
        dy = event.y_root - start_y
        if abs(dx) + abs(dy) > 3:
            self._orb_drag_moved = True
        if self._orb_drag_moved:
            x, y = self._clamp_window_position(88, 88, window_x + dx, window_y + dy)
            self.root.geometry(f"88x88{x:+d}{y:+d}")

    def _orb_release(self, _event):
        if self._orb_drag_start is not None and not self._orb_drag_moved:
            self._open_full_workspace("type")
        self._orb_drag_start = None
        self._orb_drag_moved = False

    def _show_orb_menu(self, event):
        """Show actions that remain reachable while the window is borderless."""
        try:
            self._orb_menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                self._orb_menu.grab_release()
            except self.tk.TclError:
                pass
        return "break"

    def _quit_app(self):
        """Close ALFRED completely and ask background voice capture to stop."""
        self._closing = True
        stop_event = getattr(self, "_voice_stop", None)
        if stop_event is not None:
            stop_event.set()
        pause_event = getattr(self, "_voice_pause", None)
        if pause_event is not None:
            pause_event.clear()
        self.root.destroy()

    def _clamp_window_position(self, width, height, x, y):
        """Keep a dragged window's top-left corner fully on-screen.

        The orb and its expanded panel are borderless and always-on-top, so
        a free drag with no bounds check (unlike _set_window_geometry, used
        everywhere else the window is repositioned) could push the window
        off-screen with no title bar left to grab it back by.
        """
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        x = max(0, min(x, max(0, screen_width - width)))
        y = max(0, min(y, max(0, screen_height - height)))
        return x, y

    def _set_window_geometry(self, width, height, center_x=None, center_y=None):
        """Place a window fully inside the current display work area."""
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        width = min(width, max(1, screen_width - 24))
        height = min(height, max(1, screen_height - 48))
        if center_x is None:
            center_x = screen_width // 2
        if center_y is None:
            center_y = screen_height // 2
        x = max(12, min(screen_width - width - 12, center_x - width // 2))
        y = max(12, min(screen_height - height - 36, center_y - height // 2))
        self.root.geometry(f"{width}x{height}{x:+d}{y:+d}")

    def _set_orb_transparency(self, enabled):
        """Use the Windows colour key only for the borderless orb and panel."""
        try:
            self.root.wm_attributes("-transparentcolor", self.BACKGROUND if enabled else "")
        except self.tk.TclError:
            # Other window managers may not support colour-key transparency.
            pass

    def _expand_orb(self):
        """Expand into a small dashboard without allowing it off-screen."""
        if self.orb_expanded or self.workspace_open:
            return
        center_x = self.root.winfo_x() + 44
        center_y = self.root.winfo_y() + 44
        self.orb_expanded = True
        self._set_window_geometry(380, 470, center_x, center_y)
        self._orb_panel.place(x=0, y=0, width=380, height=470)
        self._orb_canvas.place(x=8, y=14, width=88, height=88)
        self.root.lift()

    def _open_full_workspace(self, action=None):
        """Open the full assistant workspace centred on the display."""
        self.orb_expanded = False
        self.workspace_open = True
        self._orb_panel.place_forget()
        self._orb_canvas.place_forget()
        # The full workspace uses a normal Windows title bar like the
        # reference dashboard. Only the compact floating orb is borderless.
        self.root.overrideredirect(False)
        self.root.wm_attributes("-topmost", False)
        self._set_orb_transparency(False)
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        self.root.minsize(
            min(850, max(1, screen_width - 24)),
            min(580, max(1, screen_height - 48)),
        )
        width = min(1600, max(1, screen_width - 24))
        height = min(920, max(1, screen_height - 60))
        self._set_window_geometry(width, height)
        self.root.lift()
        self.root.focus_force()
        self._style_titlebar()
        # Reapply dark title-bar colours after Windows recreates the frame.
        self.root.after(300, self._style_titlebar)
        if action == "desktop":
            callback = self._screen_action
        elif action == "files":
            callback = self._find_file_action
        elif action == "settings":
            callback = self.mode_picker.focus_set
        else:
            callback = self.input.focus_set
        if getattr(self, "_boot_pending", False):
            # First visit: play the boot log, then run the requested action.
            self._boot_pending = False
            self._boot_callbacks.append(callback)
            # Re-check now: Ollama may have finished starting since launch.
            self._diagnostics, self._boot_waits = None, 0
            self._start_background_diagnostics(local_retries=3)
            self.root.after(350, self._run_boot_sequence)
        else:
            self.root.after(200, callback)

    def _style_titlebar(self):
        """Give the Windows title bar the HUD's dark colours (best effort)."""
        if not sys.platform.startswith("win"):
            return
        try:
            import ctypes

            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())

            def set_attribute(code, value):
                data = ctypes.c_int(value)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, code, ctypes.byref(data), ctypes.sizeof(data))

            def colorref(color):
                r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
                return r | (g << 8) | (b << 16)

            set_attribute(20, 1)   # immersive dark mode
            set_attribute(19, 1)   # same switch on older Windows 10 builds
            set_attribute(35, colorref(self.SIDEBAR))       # caption colour
            set_attribute(36, colorref(PALETTE.accent_soft))  # caption text
            set_attribute(34, colorref(self.BORDER))        # window border
        except Exception:
            pass

    def _configure_styles(self):
        style = self.ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except self.tk.TclError:
            pass

    # ------------------------------------------------------------------
    # Workspace layout
    # ------------------------------------------------------------------
    def _draw_brand_mark(self, canvas, size):
        """A tiny static reactor glyph for the navigation bar."""
        c, mid, r = canvas, size / 2, size / 2 - 2
        c.create_oval(mid - r, mid - r, mid + r, mid + r, outline=self.ACCENT_DARK, width=2)
        c.create_arc(mid - r, mid - r, mid + r, mid + r, start=30, extent=95,
                     style="arc", outline=self.ACCENT, width=2)
        c.create_arc(mid - r, mid - r, mid + r, mid + r, start=210, extent=95,
                     style="arc", outline=self.ACCENT, width=2)
        for k, shade in ((0.46, "#0f4f6e"), (0.32, "#258eff"), (0.18, "#e9fdff")):
            rr = r * k * 1.6 / 1.6
            c.create_oval(mid - rr, mid - rr, mid + rr, mid + rr, fill=shade, outline="")

    def _nav_button(self, parent, label, action):
        tk, F = self.tk, self.fonts
        holder = tk.Frame(parent, bg=self.SIDEBAR)
        holder.pack(side="left")
        button = tk.Button(
            holder, text=label.upper(), command=action, bg=self.SIDEBAR,
            fg=self.MUTED, activebackground=self.SIDEBAR,
            activeforeground=self.ACCENT, relief="flat", bd=0,
            highlightthickness=0, padx=14, pady=11, font=F.l(11), cursor="hand2",
        )
        button.pack()
        underline = tk.Frame(holder, bg=self.SIDEBAR, height=2)
        underline.pack(fill="x")

        def enter(_event):
            button.configure(fg=self.ACCENT)
            underline.configure(bg=self.ACCENT)

        def leave(_event):
            button.configure(fg=self.MUTED)
            underline.configure(bg=self.SIDEBAR)

        button.bind("<Enter>", enter)
        button.bind("<Leave>", leave)
        return button

    def _build_engine_selector(self, parent):
        """Segmented AUTO / LOCAL / CLOUD switch bound to ``self.mode``."""
        tk, F = self.tk, self.fonts
        holder = tk.Frame(parent, bg=self.PANEL)
        holder.pack(side="right", padx=(0, 10))
        tk.Label(holder, text="ENGINE", bg=self.PANEL, fg=self.MUTED,
                 font=F.l(9)).pack(side="left", padx=(0, 8))
        self._engine_buttons = {}
        for value in ("auto", "local", "cloud"):
            label = tk.Label(holder, text=value.upper(), font=F.l(10),
                             padx=11, pady=3, cursor="hand2")
            label.pack(side="left", padx=1)
            label.bind("<Button-1>", lambda _e, v=value: self._select_engine(v))
            self._engine_buttons[value] = label
        self.mode_picker = holder
        self.mode.trace_add("write", lambda *_args: self._refresh_engine_buttons())
        self._refresh_engine_buttons()

    def _refresh_engine_buttons(self):
        current = self.mode.get()
        for value, label in self._engine_buttons.items():
            if value == current:
                label.configure(bg=self.ACCENT, fg="#00161d")
            else:
                label.configure(bg=self.PANEL_LIGHT, fg=self.MUTED)
        if self.stage is not None:
            self.stage.set_info(engine=current.upper())

    def _select_engine(self, value):
        if self.mode.get() != value:
            self.mode.set(value)
            self._mode_changed()

    def _build_layout(self):
        """Build the blue-terminal workspace around the live energy orb."""
        tk, F = self.tk, self.fonts
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_rowconfigure(0, weight=1)

        shell = tk.Frame(self.root, bg=self.BACKGROUND)
        shell.grid(row=0, column=0, sticky="nsew")
        shell.grid_columnconfigure(0, weight=1)
        shell.grid_rowconfigure(2, weight=1)
        shell.bind("<Configure>", self._shell_resized)

        # Top terminal bar, arranged like the supplied blue-dashboard reference.
        nav = tk.Frame(shell, bg=self.SIDEBAR, height=54)
        nav.grid(row=0, column=0, sticky="ew")
        nav.pack_propagate(False)

        brand = tk.Frame(nav, bg=self.SIDEBAR)
        brand.pack(side="left", padx=(16, 12), pady=7)
        mark = tk.Canvas(
            brand, width=31, height=31, bg=self.SIDEBAR,
            highlightthickness=0, bd=0,
        )
        mark.pack(side="left", padx=(0, 8))
        self._draw_brand_mark(mark, 31)
        tk.Label(
            brand, text="ALFRED", bg=self.SIDEBAR, fg=self.TEXT,
            font=F.d(14, True),
        ).pack(side="left")
        tk.Label(
            brand, text="ONLINE", bg=self.SIDEBAR,
            fg=self.ACCENT, font=F.m(8),
        ).pack(side="left", padx=(12, 8))
        tk.Frame(brand, bg=self.BORDER, width=1, height=20).pack(
            side="left", padx=(0, 8)
        )
        tk.Label(
            brand, text="CREATOR · DHARANI DHARAN K.S.",
            bg=self.SIDEBAR, fg=self.MUTED, font=F.m(7),
        ).pack(side="left")

        title = tk.Label(
            nav, text="PERSONAL WORLD CONTROLLER  //  BLUE TERMINAL",
            bg=self.PANEL, fg="#a8d8f4", font=F.m(9),
            padx=18, pady=7,
            highlightthickness=1, highlightbackground=self.BORDER,
        )
        title.place(relx=0.50, rely=0.50, anchor="center")

        # Clock is packed first so it stays at the far right.
        clock = tk.Frame(nav, bg=self.SIDEBAR)
        clock.pack(side="right", padx=(0, 12))
        tk.Label(
            clock, textvariable=self.clock_text, bg=self.SIDEBAR,
            fg=self.ACCENT, font=F.m(12),
        ).pack(anchor="e")
        tk.Label(
            clock, textvariable=self.date_text, bg=self.SIDEBAR,
            fg=self.MUTED, font=F.l(8),
        ).pack(anchor="e")

        self._orb_button = tk.Button(
            nav, text="ORB", command=self._collapse_to_orb,
            bg=self.SIDEBAR, fg=self.ACCENT,
            activebackground=self.PANEL_LIGHT, activeforeground=self.TEXT,
            relief="flat", bd=0, padx=12, pady=5,
            highlightthickness=1, highlightbackground=self.BORDER,
            font=F.l(9), cursor="hand2",
        )
        self._orb_button.pack(side="right", padx=(7, 10))

        zoom_holder = tk.Frame(
            nav, bg=self.PANEL, highlightthickness=1,
            highlightbackground=self.BORDER,
        )
        zoom_holder.pack(side="right", padx=(0, 8), pady=8)
        def zoom_button(text, command, width=3):
            button = tk.Button(
                zoom_holder, text=text, command=command,
                bg=self.PANEL, fg=self.MUTED,
                activebackground=self.PANEL_LIGHT, activeforeground=self.ACCENT,
                relief="flat", bd=0, width=width, padx=2, pady=3,
                font=F.m(8), cursor="hand2",
            )
            button.pack(side="left")
            return button

        zoom_button("−", lambda: self._change_zoom(-0.1))
        self._zoom_readout = tk.Label(
            zoom_holder, text="100%", bg=self.PANEL,
            fg=self.TEXT, font=F.m(8), width=5,
        )
        self._zoom_readout.pack(side="left", padx=2)
        zoom_button("+", lambda: self._change_zoom(0.1))
        zoom_button("FIT", lambda: self._set_zoom(1.0), width=4)

        # AUTO / LOCAL / CLOUD selector lives in the header, not the chat panel.
        self._build_engine_selector(nav)

        self._voice_header = tk.Frame(nav, bg=self.SIDEBAR)
        self._voice_icon = tk.Canvas(
            self._voice_header, width=26, height=26, bg=self.SIDEBAR,
            highlightthickness=0, bd=0,
        )
        self._voice_icon.pack(side="left", padx=(0, 5))
        self._voice_label = tk.Label(
            self._voice_header, text="VOICE · LISTENING",
            bg=self.SIDEBAR, fg=self.ACCENT, font=F.l(9),
        )
        self._voice_label.pack(side="left")
        self._voice_header.pack_forget()

        # Thin animated rail below the header.
        self._rail = tk.Canvas(
            shell, height=6, bg=self.BACKGROUND,
            highlightthickness=0, bd=0,
        )
        self._rail.grid(row=1, column=0, sticky="ew")
        self._rail_sweep = None
        self._rail.bind("<Configure>", self._rail_resized)

        # Three-column dashboard body.
        body = tk.Frame(shell, bg=self.BACKGROUND)
        body.grid(row=2, column=0, sticky="nsew", padx=12, pady=(8, 6))
        body.grid_columnconfigure(0, weight=2, minsize=220)
        body.grid_columnconfigure(1, weight=5, minsize=500)
        body.grid_columnconfigure(2, weight=2, minsize=220)
        body.grid_rowconfigure(0, weight=1)

        def panel(parent, title, *, row=0, column=0, sticky="nsew",
                  padx=0, pady=0):
            outer = tk.Frame(
                parent, bg=self.PANEL, highlightthickness=1,
                highlightbackground=self.BORDER, bd=0,
            )
            outer.grid(row=row, column=column, sticky=sticky, padx=padx, pady=pady)
            outer.grid_columnconfigure(0, weight=1)
            outer.grid_rowconfigure(1, weight=1)
            header = tk.Frame(outer, bg=self.PANEL_LIGHT, height=31)
            header.grid(row=0, column=0, sticky="ew")
            header.pack_propagate(False)
            tk.Label(
                header, text=title, bg=self.PANEL_LIGHT,
                fg=self.ACCENT, font=F.l(10), anchor="w",
            ).pack(side="left", padx=10)
            content_frame = tk.Frame(outer, bg=self.PANEL)
            content_frame.grid(row=1, column=0, sticky="nsew", padx=8, pady=7)
            content_frame.grid_columnconfigure(0, weight=1)
            content_frame.grid_rowconfigure(0, weight=1)
            return outer, content_frame

        # LEFT: live system log and subsystem status.
        left = tk.Frame(body, bg=self.BACKGROUND)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(0, weight=3)
        left.grid_rowconfigure(1, weight=2)

        _log_panel, log_body = panel(
            left, "SYSTEM LOG", row=0, sticky="nsew", pady=(0, 7)
        )
        self._system_log_widget = tk.Text(
            log_body, wrap="word", state="disabled",
            bg=self.PANEL, fg="#88aeca", insertbackground=self.TEXT,
            relief="flat", bd=0, highlightthickness=0,
            font=F.m(9), padx=3, pady=2, spacing1=2, spacing3=4,
        )
        self._system_log_widget.grid(row=0, column=0, sticky="nsew")
        self._system_log_widget.tag_configure("log_time", foreground=self.MUTED)
        self._system_log_widget.tag_configure("log_ok", foreground=self.ACCENT)
        self._system_log_widget.tag_configure("log_warn", foreground=self.AMBER)

        _service_panel, service_body = panel(
            left, "CORE SERVICES", row=1, sticky="nsew"
        )
        services = (
            ("LOCAL ENGINE", "CHECKING"),
            ("CLOUD ENGINE", "CHECKING"),
            ("SCREEN VISION", "CHECKING"),
            ("MEMORY LINK", "CHECKING"),
            ("PRIVACY GUARD", "ACTIVE"),
        )
        self._service_widgets = {}
        for index, (name, value) in enumerate(services):
            row_frame = tk.Frame(service_body, bg=self.PANEL)
            row_frame.grid(row=index, column=0, sticky="ew", pady=4)
            row_frame.grid_columnconfigure(0, weight=1)
            tk.Label(
                row_frame, text=name, bg=self.PANEL, fg=self.MUTED,
                font=F.l(8), anchor="w",
            ).grid(row=0, column=0, sticky="w")
            value_label = tk.Label(
                row_frame, text=value, bg=self.PANEL, fg=self.ACCENT,
                font=F.m(8), anchor="e",
            )
            value_label.grid(row=0, column=1, sticky="e")
            self._service_widgets[name] = value_label

        # CENTRE: the orb is the hero. There is no transcript card underneath.
        centre = tk.Frame(body, bg=self.BACKGROUND)
        centre.grid(row=0, column=1, sticky="nsew", padx=7)
        centre.grid_columnconfigure(0, weight=1)
        centre.grid_rowconfigure(0, weight=0, minsize=28)
        centre.grid_rowconfigure(1, weight=1, minsize=560)

        state_track = tk.Frame(centre, bg=self.BACKGROUND)
        state_track.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        self._state_track_labels = {}
        for key, label_text in (
            ("standby", "○ STANDBY"),
            ("listen", "○ LISTEN"),
            ("think", "○ THINK"),
            ("speak", "○ SPEAK"),
            ("act", "○ ACT"),
        ):
            label = tk.Label(
                state_track, text=label_text, bg=self.BACKGROUND,
                fg=self.MUTED, font=F.m(8),
            )
            label.pack(side="left", expand=True)
            self._state_track_labels[key] = label

        self._stage_canvas = tk.Canvas(
            centre, height=760, bg=self.BACKGROUND,
            highlightthickness=0, bd=0,
        )
        self._stage_canvas.grid(row=1, column=0, sticky="nsew")
        self.stage = HudStage(
            self._stage_canvas, F, PALETTE, boot=True, show_side_panels=False
        )
        self._stage_canvas.bind("<Configure>", self._stage_resized)
        self.stage.set_info(engine=self.mode.get().upper())
        self.stage.set_caption("ALFRED  //  READY")

        # Keep a transcript model for streaming, history and existing commands,
        # but do not display a large conversation panel below the hero orb.
        self.transcript = tk.Text(
            shell, wrap="word", state="disabled",
            bg=self.PANEL, fg=self.TEXT, insertbackground=self.TEXT,
            relief="flat", borderwidth=0, highlightthickness=0,
            padx=8, pady=6, font=F.b(12), spacing1=3, spacing3=6,
            selectbackground="#0d3a52", cursor="arrow",
        )
        self._configure_transcript_tags()
        self._hero_caption_job = None

        # RIGHT: combine session, route and resource readings into one
        # compact live-status card; recent events get the only other card.
        right = tk.Frame(body, bg=self.BACKGROUND)
        right.grid(row=0, column=2, sticky="nsew", padx=(7, 0))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(0, weight=0)
        right.grid_rowconfigure(1, weight=1)

        _status_panel, status_body = panel(
            right, "SYSTEM STATUS", row=0, pady=(0, 7)
        )
        status_body.grid_columnconfigure(0, weight=1)

        session_line = tk.Frame(status_body, bg=self.PANEL)
        session_line.grid(row=0, column=0, sticky="ew", pady=(0, 7))
        tk.Label(
            session_line, text="SESSION REQUESTS", bg=self.PANEL,
            fg=self.MUTED, font=F.l(8), anchor="w",
        ).pack(side="left")
        self._session_activity_label = tk.Label(
            session_line, text="0", bg=self.PANEL, fg=self.TEXT,
            font=F.m(15), anchor="e",
        )
        self._session_activity_label.pack(side="right")

        tk.Frame(status_body, bg=self.BORDER, height=1).grid(
            row=1, column=0, sticky="ew", pady=(0, 6)
        )
        tk.Label(
            status_body, text="CURRENT ENGINE ROUTE", bg=self.PANEL,
            fg=self.MUTED, font=F.l(8), anchor="w",
        ).grid(row=2, column=0, sticky="w")
        self._route_status_label = tk.Label(
            status_body, text="AWAITING", bg=self.PANEL, fg=self.TEXT,
            font=F.m(14), anchor="w",
        )
        self._route_status_label.grid(row=3, column=0, sticky="w", pady=(2, 0))
        self._route_description_label = tk.Label(
            status_body, text="No request routed yet.",
            bg=self.PANEL, fg=self.MUTED, font=F.m(8), anchor="w",
        )
        self._route_description_label.grid(row=4, column=0, sticky="w")

        tk.Frame(status_body, bg=self.BORDER, height=1).grid(
            row=5, column=0, sticky="ew", pady=(7, 6)
        )
        self._metric_widgets = {}
        for index, name in enumerate(("CPU", "RAM", "DISK")):
            row_frame = tk.Frame(status_body, bg=self.PANEL)
            row_frame.grid(row=6 + index, column=0, sticky="ew", pady=2)
            row_frame.grid_columnconfigure(1, weight=1)
            tk.Label(
                row_frame, text=name, bg=self.PANEL, fg=self.MUTED,
                font=F.l(8), width=6, anchor="w",
            ).grid(row=0, column=0, sticky="w")
            value = tk.Label(
                row_frame, text="--", bg=self.PANEL, fg=self.ACCENT,
                font=F.m(9), anchor="e",
            )
            value.grid(row=0, column=1, sticky="e")
            self._metric_widgets[name.lower()] = value

        _activity_panel, activity_body = panel(
            right, "RECENT ACTIVITY", row=1
        )
        self._recent_activity_widget = tk.Text(
            activity_body, wrap="word", state="disabled",
            bg=self.PANEL, fg="#88aeca", insertbackground=self.TEXT,
            relief="flat", bd=0, highlightthickness=0,
            font=F.m(8), padx=2, pady=2, spacing1=2, spacing3=5,
        )
        self._recent_activity_widget.grid(row=0, column=0, sticky="nsew")
        self._recent_activity_widget.tag_configure("recent_time", foreground=self.MUTED)
        self._recent_activity_widget.tag_configure("recent_label", foreground=self.ACCENT)

        # Bottom command bar spans all three columns.
        composer_shell = tk.Frame(
            shell, bg=self.SIDEBAR, highlightthickness=1,
            highlightbackground=self.BORDER, bd=0,
        )
        composer_shell.grid(row=3, column=0, sticky="ew", padx=12, pady=(0, 5))
        composer_shell.grid_columnconfigure(1, weight=1)
        tk.Label(
            composer_shell, text="»", bg=self.SIDEBAR, fg=self.ACCENT,
            font=F.l(20),
        ).grid(row=0, column=0, padx=(12, 8), pady=9)
        self.input = tk.Entry(
            composer_shell, bg=self.PANEL_LIGHT, fg=self.TEXT,
            insertbackground=self.ACCENT, relief="flat", bd=0,
            font=F.m(11), highlightthickness=1,
            highlightbackground=self.BORDER, highlightcolor=self.ACCENT,
        )
        self.input.grid(row=0, column=1, sticky="ew", ipady=9, pady=8)
        self.input.bind("<Return>", self._send_message)
        self.input.bind("<KeyRelease>", self._input_activity)
        self.compose_text.set("VOICE / COMMAND LINK  ·  SPEAK OR TYPE TO ALFRED")
        self.send_button = tk.Button(
            composer_shell, text="SEND  »", command=self._send_message,
            bg=self.ACCENT, fg="#00161d", activebackground=PALETTE.accent_soft,
            activeforeground="#00161d", disabledforeground="#2d6a79",
            relief="flat", bd=0, highlightthickness=0, font=F.l(10),
            padx=18, pady=7, cursor="hand2",
        )
        self.send_button.grid(row=0, column=2, padx=8, pady=8)

        # Footer status mirrors the actual engine/voice state.
        status_bar = tk.Frame(shell, bg=self.BACKGROUND)
        status_bar.grid(row=4, column=0, sticky="ew", padx=15, pady=(0, 4))
        tk.Label(
            status_bar, textvariable=self.status, bg=self.BACKGROUND,
            fg=self.MUTED, font=F.m(8),
        ).pack(side="left")
        tk.Label(
            status_bar, text="ALFRED  ·  DHARANI DHARAN K.S.",
            bg=self.BACKGROUND, fg=self.BORDER, font=F.l(8),
        ).pack(side="right")
        tk.Label(
            status_bar, textvariable=self.latency_text, bg=self.BACKGROUND,
            fg=self.MUTED, font=F.m(8),
        ).pack(side="right", padx=14)

        self._record_activity("SYSTEM", "ALFRED holographic command centre initialised", "info")

    def _show_hero_readout(self, sender, message, level="ok"):
        """Show one compact live readout below the orb instead of a chat panel."""
        stage = getattr(self, "stage", None)
        if stage is None:
            return
        text = " ".join(str(message).split())
        if not text:
            return
        limit = 92
        if len(text) > limit:
            text = text[:limit - 1].rstrip() + "…"
        prefix = "ALFRED" if sender.upper() == "ALFRED" else sender.upper()
        stage.set_caption(f"{prefix}  //  {text}", level)
        job = getattr(self, "_hero_caption_job", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        self._hero_caption_job = self.root.after(
            8500, self._restore_hero_readout
        )

    def _restore_hero_readout(self):
        self._hero_caption_job = None
        stage = getattr(self, "stage", None)
        if stage is not None:
            state = getattr(self, "_core_state", "idle")
            stage.set_caption(
                self.CORE_CAPTIONS.get(state, state),
                "warn" if state == "alert" else "ok",
            )

    def _configure_transcript_tags(self):
        t, F = self.transcript, self.fonts
        t.tag_configure("assistant_name", foreground=self.ACCENT, font=F.l(11),
                        spacing1=12, spacing3=2)
        t.tag_configure("user_name", foreground="#9fc6d8", font=F.l(11),
                        spacing1=12, spacing3=2)
        t.tag_configure("alert_name", foreground=self.AMBER, font=F.l(11),
                        spacing1=12, spacing3=2)
        t.tag_configure("assistant_body", foreground=self.TEXT, font=F.b(13),
                        lmargin1=14, lmargin2=14, spacing3=8)
        t.tag_configure("user_body", foreground="#b4d3e0", font=F.b(13),
                        lmargin1=14, lmargin2=14, spacing3=10)
        t.tag_configure("system_body", foreground=self.MUTED, font=F.m(10),
                        lmargin1=14, lmargin2=14, spacing3=8)
        t.tag_configure("alert_body", foreground=mix(self.AMBER, "#ffffff", 0.35),
                        font=F.b(13), lmargin1=14, lmargin2=14, spacing3=8)
        t.tag_configure("boot_line", foreground=self.MUTED, font=F.m(11),
                        spacing1=1, spacing3=1)
        t.tag_configure("boot_ok", foreground=self.ACCENT, font=F.m(11))
        t.tag_configure("boot_warn", foreground=self.AMBER, font=F.m(11))
        t.tag_configure("heading1", foreground=self.ACCENT, font=F.l(15),
                        spacing1=10, spacing3=5)
        t.tag_configure("heading2", foreground=self.TEXT, font=F.l(13),
                        spacing1=8, spacing3=4)
        t.tag_configure("inline_bold", font=F.l(13))
        t.tag_configure("inline_italic", font=(F.body, 13, "italic"))
        t.tag_configure("inline_code", foreground="#b9f3ff",
                        background=self.PANEL_LIGHT, font=F.m(11))
        t.tag_configure("code_block", foreground="#b9f3ff", background="#06101b",
                        font=F.m(11), lmargin1=22, lmargin2=22, rmargin=10,
                        spacing1=3, spacing3=5)
        t.tag_configure("list_marker", foreground=self.ACCENT, font=F.l(13))
        t.tag_configure("separator", foreground=self.BORDER)
        t.tag_configure("unrevealed", elide=True)
        t.tag_configure("cursor", foreground=self.ACCENT, font=F.m(13))

    def _shell_resized(self, event):
        """Give the orb stage as much vertical room as the workspace allows."""
        wanted = 560 if event.height < 700 else 760
        try:
            if int(float(self._stage_canvas.cget("height"))) != wanted:
                self._stage_canvas.configure(height=wanted)
        except Exception:
            pass

    def _stage_resized(self, event):
        self.stage.relayout(event.width, event.height)
        self.stage.set_info(engine=self.mode.get().upper())
        if self._memory_count is not None:
            self.stage.set_info(memory=self._memory_text())
        self.stage.set_state(self._core_state)

    def _memory_text(self):
        count = self._memory_count
        return f"{count} RECORD{'S' if count != 1 else ''}"

    def _rail_resized(self, event):
        self._draw_command_rail(self._rail, event.width)
        self._rail_sweep = self._rail.create_line(
            0, 0, 0, 0, fill=PALETTE.accent_soft, width=2)

    def _draw_command_rail(self, canvas, width):
        """Redraw a thin, segmented instrument line only when resized."""
        canvas.delete("all")
        if width < 1:
            return
        canvas.create_line(0, 4, width, 4, fill=self.BORDER)
        canvas.create_line(0, 4, min(110, width), 4, fill=self.ACCENT, width=2)
        for x in range(118, min(width, 220), 12):
            canvas.create_line(x, 2, min(x + 5, width), 6, fill="#2b88a8")

    # ------------------------------------------------------------------
    # Chat rendering
    # ------------------------------------------------------------------
    def _append_message(self, sender, message, kind="assistant", animate=False):
        self._finish_reveal()
        transcript = self.transcript
        at_bottom = transcript.yview()[1] >= 0.97
        transcript.configure(state="normal")
        if kind == "user":
            name_tag, body_tag, glyph = "user_name", "user_body", "›"
        elif kind == "system":
            name_tag, body_tag, glyph = "assistant_name", "system_body", "·"
        elif kind == "alert":
            name_tag, body_tag, glyph = "alert_name", "alert_body", "!"
        else:
            name_tag, body_tag, glyph = "assistant_name", "assistant_body", "»"
        transcript.insert("end", f"{glyph} {sender}\n", name_tag)
        start = transcript.index("end-1c")
        self._insert_formatted_body(message, (body_tag,))
        if animate and kind in ("assistant", "alert"):
            self._begin_reveal(start)
        transcript.configure(state="disabled")
        if at_bottom or kind == "user":
            transcript.see("end")

    def _begin_reveal(self, start):
        """Hide the new message, then uncover it a few characters at a time."""
        t = self.transcript
        end = t.index("end-1c")
        total = len(t.get(start, end))
        if total <= 0:
            return
        t.mark_set("rv_head", start)
        t.mark_gravity("rv_head", "left")
        t.tag_add("unrevealed", start, end)
        duration = max(0.45, min(2.2, total * 0.012))
        self._reveal = {"step": max(1, math.ceil(total / (duration / 0.016)))}
        self._set_core_state("speaking")
        self._reveal_job = self.root.after(16, self._reveal_tick)

    def _reveal_tick(self):
        reveal = self._reveal
        if not reveal:
            return
        t = self.transcript
        at_bottom = t.yview()[1] >= 0.97
        t.configure(state="normal")
        self._remove_cursor()
        end = t.index("end-1c")
        head = t.index(f"rv_head + {reveal['step']} chars")
        done = t.compare(head, ">=", end)
        if done:
            head = end
        t.tag_remove("unrevealed", "rv_head", head)
        t.mark_set("rv_head", head)
        if not done:
            t.insert(head, "▌", ("cursor",))
        t.configure(state="disabled")
        if at_bottom:
            t.see("end")
        if done:
            self._finish_reveal()
        else:
            self._reveal_job = self.root.after(16, self._reveal_tick)

    def _remove_cursor(self):
        ranges = self.transcript.tag_ranges("cursor")
        if ranges:
            self.transcript.delete(ranges[0], ranges[1])

    def _finish_reveal(self):
        """Instantly show any text still being typed out."""
        job = getattr(self, "_reveal_job", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
            self._reveal_job = None
        if not getattr(self, "_reveal", None):
            return
        self._reveal = None
        t = self.transcript
        t.configure(state="normal")
        self._remove_cursor()
        t.tag_remove("unrevealed", "1.0", "end")
        t.configure(state="disabled")
        self._settle_core_state()

    def _cancel_reveal(self):
        job = getattr(self, "_reveal_job", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        self._reveal_job = None
        self._reveal = None

    # ------------------------------------------------------------------
    # Sending and receiving
    # ------------------------------------------------------------------
    def _set_busy(self, busy):
        self.busy = busy
        self.send_button.configure(state="disabled" if busy else "normal")
        self.status.set("PROCESSING · PLEASE WAIT" if busy else "READY · LOCAL + CLOUD ROUTING")
        if busy:
            self._set_core_state("thinking")
        else:
            self.compose_text.set("MESSAGE ALFRED")
            self._settle_core_state()

    def _send_message(self, _event=None):
        message = self.input.get().strip()
        # Handle exit on the Tk main thread, even while an AI reply is running.
        if message.casefold() == "exit":
            self._quit_app()
            return "break"
        if self.busy:
            return "break"
        if not message:
            return "break"
        self.input.delete(0, "end")
        self._append_message("YOU", message, "user")
        self._record_activity("INPUT", message)
        if getattr(self, "_voice_enabled", False):
            self._voice_pause.set()
            self.messages.put(("voice_state", "processing"))
        self._sent_at = time.perf_counter()
        self._set_busy(True)
        threading.Thread(
            target=self._process_message,
            args=(message, self.mode.get()),
            daemon=True,
        ).start()
        return "break"

    def _process_message(self, message, mode, speak_response=False):
        """Process a message and speak only voice-originated or explicit test replies."""
        try:
            normalized_message = str(message).casefold().strip()
            # This explicit command tests TTS inside the running GUI process.
            # Normal typed chat remains silent.
            voice_test = normalized_message in {
                "voice test", "test voice", "test speech",
            }
            if voice_test:
                self.messages.put(("route", "voice test"))
                response = "Sir, ALFRED's local speech output test is working."
            else:
                command = self._handle_command(message, mode)
                if command is not None:
                    self.messages.put(("route", "command"))
                    response = command
                else:
                    reply = respond_to_message(
                        message,
                        mode,
                        on_chunk=lambda chunk: self.messages.put(("chunk", chunk)),
                        on_route=lambda route: self.messages.put(("route", route)),
                    )
                    response = reply.text

            enable_confirmation = (
                normalized_message in ("voice on", "start voice", "enable voice")
                and getattr(self, "_voice_enabled", False)
            )
            should_speak = bool(speak_response or enable_confirmation or voice_test)
            speech_error = None
            if should_speak:
                source = (
                    "microphone" if speak_response
                    else "explicit-test" if voice_test
                    else "voice-mode-confirmation"
                )
                started_at = time.perf_counter()
                try:
                    from interface.voice_assistant import speak
                    self._speech_active = True
                    self._barge_in_window = bool(getattr(self, "_voice_enabled", False))
                    # Keep the verified listener active while TTS is playing.
                    # A matching live voice command can then interrupt playback.
                    if getattr(self, "_voice_enabled", False):
                        self._voice_pause.clear()
                    self.messages.put(("voice_state", "speaking"))
                    logging.getLogger(__name__).info(
                        "GUI speech request started (source=%s, characters=%d)",
                        source, len(str(response)),
                    )
                    speak(str(response))
                    logging.getLogger(__name__).info(
                        "GUI speech request completed (source=%s, elapsed=%.2fs)",
                        source, time.perf_counter() - started_at,
                    )
                except Exception as error:
                    speech_error = f"{type(error).__name__}: {error}"
                    logging.getLogger(__name__).exception(
                        "GUI speech request failed (source=%s)", source
                    )
                finally:
                    self._speech_active = False
                    # Do not reopen capture yet when a verified barge-in command
                    # is waiting to replace the response that was interrupted.
                    if (
                        getattr(self, "_voice_enabled", False)
                        and getattr(self, "_pending_voice_command", None) is None
                    ):
                        self._voice_pause.clear()
                        self.messages.put(("voice_state", "listening"))

            self.messages.put(("response", str(response)))
            # Queue this after the text response so the visible alert is not
            # immediately overwritten by the normal READY/LISTENING status.
            if speech_error is not None:
                self.messages.put(("voice_output_error", speech_error))
            self._refresh_memory_count()
        except Exception as error:
            logging.getLogger(__name__).exception("GUI message processing failed")
            self.messages.put(("error", f"{type(error).__name__}: {error}"))

    def _start_voice_mode(self, *, announce=True):
        """Continuously listen and accept only the locally enrolled speaker.

        Startup listening skips the spoken activation delay; explicit voice-on
        commands keep the microphone paused until their confirmation finishes.
        """
        current_thread = getattr(self, "_voice_thread", None)
        if current_thread is not None and current_thread.is_alive():
            if getattr(self, "_voice_enabled", False):
                return "Voice mode is already active."
            return "The previous voice listener is still stopping. Please try again shortly."

        try:
            from interface.voice_assistant import (
                listen_for_verified_command,
                VoiceInputError,
                warmup_verified_voice,
                voice_profile_is_ready,
            )
        except ImportError:
            return (
                "Voice support is not installed. Run: "
                "python -m pip install -r requirements-voice.txt"
            )

        if not voice_profile_is_ready():
            message = (
                "Voice protection is not enrolled. In the ALFRED PowerShell window, "
                "run: python voice_test.py --enroll-voice. Record the five samples "
                "using your normal voice. Voice listening will start automatically "
                "the next time ALFRED opens."
            )
            self.messages.put(("voice_setup_required", message))
            return message

        self._voice_stop = threading.Event()
        self._voice_pause = threading.Event()
        # Explicit activation waits for its spoken confirmation. Automatic
        # startup enters local speaker-verified listening immediately.
        if announce:
            self._voice_pause.set()
        else:
            self._voice_pause.clear()
        self._voice_enabled = True
        stop_event = self._voice_stop
        pause_event = self._voice_pause
        self.messages.put((
            "voice_status",
            "VOICE MODE · LOCAL SPEAKER VERIFICATION · SPEAK NORMALLY",
        ))
        self.messages.put(("voice_state", "listening"))

        def listen_loop():
            try:
                self.messages.put((
                    "voice_status",
                    "VOICE MODE · PREPARING LOCAL SPEECH AND SPEAKER MODELS",
                ))
                # Speech recognition and speaker verification warm up locally.
                model_info = warmup_verified_voice()
                self.messages.put((
                    "voice_status",
                    "VOICE MODE ACTIVE · LOCAL SPEAKER VERIFICATION "
                    f"({model_info['device'].upper()} · {model_info['model']})",
                ))
            except Exception as error:
                if not stop_event.is_set():
                    self.messages.put((
                        "voice_error",
                        f"Local voice protection could not start: {error}",
                    ))
                self.messages.put(("voice_stopped", None))
                return

            while not stop_event.is_set():
                if pause_event.is_set():
                    stop_event.wait(0.1)
                    continue
                try:
                    during_speech = bool(getattr(self, "_barge_in_window", False))
                    phrase = listen_for_verified_command(
                        timeout=0.8 if during_speech else 3.0,
                        phrase_time_limit=6.0 if during_speech else 12.0,
                        feedback=False,
                    )
                except VoiceInputError as error:
                    reason = str(error).casefold()
                    if (
                        "didn't hear anything" in reason
                        or "couldn't make out the words" in reason
                        or "couldn't detect any words" in reason
                    ):
                        continue
                    if not stop_event.is_set():
                        self.messages.put(("voice_error", str(error)))
                    break
                except Exception as error:
                    if not stop_event.is_set():
                        self.messages.put((
                            "voice_error", f"{type(error).__name__}: {error}"
                        ))
                    break

                if stop_event.is_set() or not phrase:
                    continue
                pause_event.set()
                self.messages.put(("voice_state", "processing"))
                self.messages.put(("voice_input", phrase))

            self.messages.put(("voice_stopped", None))

        self._voice_thread = threading.Thread(
            target=listen_loop,
            name="ALFRED-Voice-Input",
            daemon=True,
        )
        self._voice_thread.start()
        return (
            "Voice mode activated. Speak normally; you do not need to say ALFRED first. "
            "Your voice is checked locally before each command is accepted."
        )

    def _stop_voice_mode(self):
        """Request a clean stop without blocking the GUI on microphone capture."""
        stop_event = getattr(self, "_voice_stop", None)
        if stop_event is not None:
            stop_event.set()
        pause_event = getattr(self, "_voice_pause", None)
        if pause_event is not None:
            pause_event.clear()
        self._voice_enabled = False
        if hasattr(self, "messages"):
            self.messages.put(("voice_state", "off"))
        return "Voice mode deactivated."

    def _collapse_to_orb(self):
        """Return the same ALFRED window to its compact orb form."""
        if not self.orb_expanded and not self.workspace_open:
            return
        center_x = self.root.winfo_x() + self.root.winfo_width() // 2
        center_y = self.root.winfo_y() + self.root.winfo_height() // 2
        self.orb_expanded = False
        self.workspace_open = False
        self._orb_panel.place_forget()
        self.root.overrideredirect(True)
        self.root.minsize(1, 1)
        self.root.wm_attributes("-topmost", True)
        self._set_orb_transparency(True)
        self._set_window_geometry(88, 88, center_x, center_y)
        self._orb_canvas.place(x=0, y=0, width=88, height=88)
        self.root.lift()

    def _bind_zoom_shortcuts(self):
        """Bind keyboard and Ctrl+trackpad/wheel zoom controls."""
        self.root.bind_all("<Control-plus>", lambda _event: self._change_zoom(0.1))
        self.root.bind_all("<Control-equal>", lambda _event: self._change_zoom(0.1))
        self.root.bind_all("<Control-minus>", lambda _event: self._change_zoom(-0.1))
        self.root.bind_all("<Control-0>", lambda _event: self._set_zoom(1.0))
        self.root.bind_all("<Control-MouseWheel>", self._on_zoom_wheel)
        # Compatibility with wheel events used by some Tk builds.
        self.root.bind_all("<Control-Button-4>", lambda _event: self._change_zoom(0.1))
        self.root.bind_all("<Control-Button-5>", lambda _event: self._change_zoom(-0.1))

    def _on_zoom_wheel(self, event):
        """Use Ctrl+wheel, including trackpads that expose pinch as wheel events."""
        if event.delta:
            self._change_zoom(0.1 if event.delta > 0 else -0.1)
        return "break"

    def _change_zoom(self, amount):
        self._set_zoom(self.zoom_level + amount)
        return "break"

    def _set_zoom(self, level):
        """Scale interface fonts while keeping the window layout compact."""
        self.zoom_level = max(0.8, min(1.8, round(level, 2)))
        zoom_readout = getattr(self, "_zoom_readout", None)
        if zoom_readout is not None:
            zoom_readout.configure(text=f"{round(self.zoom_level * 100)}%")
        self._apply_zoom_to_tree(self.root)
        if hasattr(self, "transcript"):
            for tag in self.transcript.tag_names():
                current_font = self.transcript.tag_cget(tag, "font")
                if current_font:
                    original_font = self._zoom_original_tag_fonts.setdefault(tag, current_font)
                    self.transcript.tag_configure(tag, font=self._scaled_font(original_font))
        self.status.set(
            f"ZOOM · {round(self.zoom_level * 100)}%"
        )

    def _scaled_font(self, font_spec):
        from tkinter import font as tkfont

        key = str(font_spec)
        if key not in self._zoom_fonts:
            font = tkfont.Font(root=self.root, font=font_spec)
            base_size = abs(int(font.cget("size"))) or 10
            self._zoom_base_sizes[key] = base_size
            self._zoom_fonts[key] = font
        font = self._zoom_fonts[key]
        font.configure(size=max(7, round(self._zoom_base_sizes[key] * self.zoom_level)))
        return font

    def _apply_zoom_to_tree(self, widget):
        try:
            current_font = widget.cget("font")
            if current_font:
                key = str(widget)
                original_font = self._zoom_original_widget_fonts.setdefault(key, current_font)
                widget.configure(font=self._scaled_font(original_font))
        except (self.tk.TclError, TypeError, ValueError):
            pass
        for child in widget.winfo_children():
            self._apply_zoom_to_tree(child)

    def _insert_inline_markup(self, text, tags):
        """Render basic bold, italic, and inline-code spans without markers."""
        pattern = re.compile(r"(\*\*.+?\*\*|`[^`]+`|\*[^*\n]+\*)")
        position = 0
        for match in pattern.finditer(text):
            if match.start() > position:
                self.transcript.insert("end", text[position:match.start()], tags)
            token = match.group(0)
            if token.startswith("**"):
                self.transcript.insert("end", token[2:-2], tags + ("inline_bold",))
            elif token.startswith("`"):
                self.transcript.insert("end", token[1:-1], tags + ("inline_code",))
            else:
                self.transcript.insert("end", token[1:-1], tags + ("inline_italic",))
            position = match.end()
        if position < len(text):
            self.transcript.insert("end", text[position:], tags)

    def _insert_formatted_body(self, message, base_tags):
        """Render common Markdown structure as readable native chat formatting."""
        in_code_block = False
        for line in str(message).splitlines():
            if line.strip().startswith("```"):
                in_code_block = not in_code_block
                continue
            if in_code_block:
                self.transcript.insert("end", line + "\n", base_tags + ("code_block",))
                continue

            if line.strip() in {"---", "***", "___"}:
                self.transcript.insert("end", "────────────────────────\n", base_tags + ("separator",))
                continue

            heading = re.match(r"^\s*(#{1,3})\s+(.+?)\s*$", line)
            if heading:
                heading_tag = "heading1" if len(heading.group(1)) == 1 else "heading2"
                self._insert_inline_markup(heading.group(2), base_tags + (heading_tag,))
                self.transcript.insert("end", "\n", base_tags)
                continue

            bullet = re.match(r"^(\s*)[-*]\s+(.+)$", line)
            if bullet:
                self.transcript.insert(
                    "end", bullet.group(1) + "• ", base_tags + ("list_marker",)
                )
                self._insert_inline_markup(bullet.group(2), base_tags)
                self.transcript.insert("end", "\n", base_tags)
                continue

            numbered = re.match(r"^(\s*\d+[.)])\s+(.+)$", line)
            if numbered:
                self.transcript.insert(
                    "end", numbered.group(1) + " ", base_tags + ("list_marker",)
                )
                self._insert_inline_markup(numbered.group(2), base_tags)
                self.transcript.insert("end", "\n", base_tags)
                continue

            self._insert_inline_markup(line, base_tags)
            self.transcript.insert("end", "\n", base_tags)

    # ------------------------------------------------------------------
    # Commands and quick actions (unchanged behaviour)
    # ------------------------------------------------------------------
    def _handle_command(self, message, current_mode=None):
        """Shared command processor plus UI-owned mode and voice actions."""
        result = handle_command(message, current_mode or "auto")
        if result is None:
            return None

        if result.action == "mode":
            self.messages.put(("mode", result.value))
        elif result.action == "voice_on":
            return self._start_voice_mode()
        elif result.action == "voice_off":
            return self._stop_voice_mode()
        elif result.action == "exit":
            self.messages.put(("exit_requested", None))

        return result.text

    def _run_quick_action(self, command):
        if self.busy:
            return
        self.input.delete(0, "end")
        self.input.insert(0, command)
        self.input.focus_set()
        self._send_message()

    def _screen_action(self):
        self._run_quick_action("understand screen")

    def _memory_action(self):
        self._run_quick_action("memories")

    def _open_app_action(self):
        self.input.delete(0, "end")
        self.input.insert(0, "open ")
        self.input.focus_set()

    def _find_file_action(self):
        self.input.delete(0, "end")
        self.input.insert(0, "find file ")
        self.input.focus_set()

    def _list_apps_action(self):
        if self.busy:
            return
        self._append_message("YOU", "List installed applications", "user")
        self._set_busy(True)

        def work():
            try:
                from computer.app_discovery import discover_all_applications
                apps = discover_all_applications()
                response = "\n".join(f"• {name}" for name in apps) if apps else "No Start Menu or Windows-registered applications were found."
                self.messages.put(("response", response))
            except Exception as error:
                self.messages.put(("error", f"{type(error).__name__}: {error}"))

        threading.Thread(target=work, daemon=True).start()

    def _poll_messages(self):
        if getattr(self, "_closing", False):
            return
        try:
            while True:
                kind, message = self.messages.get_nowait()

                if kind == "exit_requested":
                    self._quit_app()
                    return

                if kind == "voice_setup_required":
                    self._voice_enabled = False
                    self._set_voice_state("off")
                    self._append_message("VOICE SETUP", str(message), "alert")
                    self.status.set("VOICE SETUP REQUIRED")
                    self._flash_alert()
                    continue

                if kind == "voice_status":
                    self.status.set(str(message))
                    self._append_message("VOICE", str(message), "system")
                    if getattr(self, "_voice_enabled", False):
                        self._set_voice_state("listening")
                    continue

                if kind == "voice_state":
                    self._set_voice_state(str(message))
                    if message == "listening":
                        self.status.set("VOICE MODE · LISTENING")
                    elif message == "processing":
                        self.status.set("VOICE MODE · PROCESSING")
                    elif message == "speaking":
                        self.status.set("VOICE MODE · SPEAKING")
                    elif message == "off" and not self.busy:
                        self.status.set("READY · LOCAL + CLOUD ROUTING")
                    continue

                if kind == "voice_stopped":
                    if not getattr(self, "_voice_enabled", False):
                        self._set_voice_state("off")
                    continue

                if kind == "voice_error":
                    self._voice_enabled = False
                    self._set_voice_state("off")
                    stop_event = getattr(self, "_voice_stop", None)
                    if stop_event is not None:
                        stop_event.set()
                    self._append_message("VOICE INPUT", str(message), "alert")
                    self._record_activity("VOICE FAULT", str(message), "error")
                    self.status.set("VOICE INPUT · CHECK MICROPHONE")
                    self._flash_alert()
                    continue

                if kind == "voice_output_error":
                    self._append_message("VOICE OUTPUT", str(message), "alert")
                    self.status.set("VOICE OUTPUT · CHECK LOCAL LOG")
                    self._flash_alert()
                    continue

                if kind == "voice_input":
                    if str(message).casefold().strip() == "exit":
                        self._quit_app()
                        return
                    if self.busy:
                        if (
                            getattr(self, "_speech_active", False)
                            or getattr(self, "_barge_in_window", False)
                        ):
                            # Barge-in: keep this verified command, stop the
                            # current spoken reply, then execute it next.
                            self._pending_voice_command = str(message)
                            self._voice_pause.set()
                            self._append_message("YOU", str(message), "user")
                            self._append_message(
                                "VOICE", "Interrupting the current reply for your new command.",
                                "system",
                            )
                            try:
                                from interface.voice_assistant import interrupt_speech
                                interrupt_speech()
                            except Exception:
                                logging.getLogger(__name__).exception(
                                    "Could not interrupt local speech output"
                                )
                            continue
                        self._append_message(
                            "VOICE", "I skipped that phrase because another request is still running.",
                            "system",
                        )
                        self._voice_pause.clear()
                        self._set_voice_state("listening")
                        continue
                    self._append_message("YOU", str(message), "user")
                    self._record_activity("INPUT", str(message))
                    self._sent_at = time.perf_counter()
                    self._set_busy(True)
                    threading.Thread(
                        target=self._process_message,
                        args=(str(message), self.mode.get(), True),
                        daemon=True,
                    ).start()
                    continue

                if kind == "mode":
                    self.mode.set(message)
                    self.status.set(f"AI MODE · {message.upper()}")
                    self._append_message("PRIVACY", mode_notice(message), "system")
                    continue
                if kind == "route":
                    self.stage.set_info(route=str(message).upper())
                    self._record_activity("ROUTE", str(message).upper())
                    continue
                if kind == "memory_count":
                    self._memory_count = message
                    self.stage.set_info(memory=self._memory_text())
                    continue
                if kind == "diagnostics":
                    self._diagnostics = message
                    for _label, _status, _level, extra in message:
                        self._update_service_status(_label, _status, _level)
                        self._record_activity(
                            "SERVICE",
                            f"{_label}: {_status}",
                            _level,
                        )
                        if extra is not None:
                            self._memory_count = extra
                            self.stage.set_info(memory=self._memory_text())
                    continue
                if kind == "chunk":
                    self._stream_chunk(message)
                    continue

                self._end_stream()
                if self._sent_at is not None:
                    self.latency_text.set(
                        f"LAST RESPONSE  {time.perf_counter() - self._sent_at:.1f} s")
                    self._sent_at = None
                if kind == "response":
                    # Text that already streamed live is not typed out again.
                    self._append_message(
                        "ALFRED", message, "assistant", animate=False)
                    self._record_activity("RESPONSE", "ALFRED delivered a reply")
                else:
                    self._append_message("SYSTEM  /  FAULT", message, "alert")
                    self._record_activity("ALERT", str(message), "error")
                self._set_busy(False)
                if kind == "response":
                    self._show_hero_readout("ALFRED", message)
                else:
                    self._show_hero_readout("ATTENTION", message, level="warn")
                pending_command = getattr(self, "_pending_voice_command", None)
                self._barge_in_window = False
                if getattr(self, "_voice_enabled", False):
                    if pending_command is not None:
                        # Keep capture paused while the replacement command is run.
                        self._voice_pause.set()
                        self._set_voice_state("processing")
                        self.status.set("VOICE MODE · PROCESSING")
                    else:
                        self._voice_pause.clear()
                        self._set_voice_state("listening")
                        self.status.set("VOICE MODE · LISTENING")
                if pending_command is not None:
                    self._pending_voice_command = None
                    self._sent_at = time.perf_counter()
                    self._set_busy(True)
                    threading.Thread(
                        target=self._process_message,
                        args=(str(pending_command), self.mode.get(), True),
                        daemon=True,
                    ).start()
                if kind != "response":
                    self._flash_alert()
        except queue.Empty:
            pass
        if not getattr(self, "_closing", False):
            self.root.after(100, self._poll_messages)

    def _stream_chunk(self, text):
        """Show local-model output live as it is generated."""
        t = self.transcript
        at_bottom = t.yview()[1] >= 0.97
        t.configure(state="normal")
        if not self._stream_active:
            self._finish_reveal()
            t.mark_set("stream_start", "end-1c")
            t.mark_gravity("stream_start", "left")
            t.insert("end", "» ALFRED\n", "assistant_name")
            self._stream_active = True
            self._set_core_state("speaking")
        t.insert("end", text, "assistant_body")
        t.configure(state="disabled")
        if at_bottom:
            t.see("end")

    def _end_stream(self):
        """Remove the raw streamed text so the formatted reply can replace it."""
        if not getattr(self, "_stream_active", False):
            return False
        t = self.transcript
        t.configure(state="normal")
        t.delete("stream_start", "end-1c")
        t.mark_unset("stream_start")
        t.configure(state="disabled")
        self._stream_active = False
        return True

    def _mode_changed(self, _event=None):
        self.status.set(f"AI MODE · {self.mode.get().upper()}")
        self._append_message("SYSTEM", f"AI mode changed to {self.mode.get().upper()}.", "system")
        self._append_message("PRIVACY", mode_notice(self.mode.get()), "system")

    def _new_chat(self):
        if self.busy:
            return
        from ai_engine.local_ai import reset_conversation_history
        reset_conversation_history()
        self._cancel_reveal()
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        self.transcript.configure(state="disabled")
        self._append_message(
            "ALFRED",
            "New conversation started. Your saved long-term memories remain unchanged.",
            "assistant",
        )
        self._settle_core_state()
        self.input.focus_set()


def launch():
    """Start ALFRED's desktop interface."""
    import tkinter as tk

    root = tk.Tk()
    AlfredDesktopApp(root)
    root.mainloop()


if __name__ == "__main__":
    launch()
