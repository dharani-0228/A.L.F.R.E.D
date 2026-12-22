"""Native Tkinter desktop interface for ALFRED, styled as a JARVIS-like HUD.

The interface uses only Python's standard library. Long-running AI and
computer-inspection work runs in a worker thread so the window stays responsive.
The visual building blocks (animated orb core, HUD frames, telemetry stage and
fonts) live in ``interface/hud.py``.
"""

from __future__ import annotations

import datetime
import math
import queue
import re
import sys
import threading
import time

from interface.hud import PALETTE, HudFrame, HudStage, OrbCore, mix, resolve_fonts
from interface.telemetry import SystemTelemetry, format_uptime


def mode_notice(mode: str) -> str:
    """Explain where prompts are processed in each routing mode."""
    if mode == "cloud":
        return "Cloud mode sends prompts to Groq. Avoid passwords, API keys, and sensitive information."
    if mode == "auto":
        return "Auto mode can route complex prompts to Groq. Privacy detection is heuristic, not a guarantee."
    return "Local mode uses NVIDIA Nemotron through Ollama on this computer."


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
        fmt = lambda value: "--" if value is None else f"{value:.0f}%"
        self.panel_stats.set(f"CPU {fmt(cpu)}   ·   RAM {fmt(ram)}")
        self.root.after(1000, self._slow_tick)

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

    # ------------------------------------------------------------------
    # Floating orb and quick panel
    # ------------------------------------------------------------------
    @staticmethod
    def _draw_hologram(canvas, size, background):
        """Draw a compact, scalable holographic head using canvas primitives.

        All geometry is expressed as a fraction of ``size`` so the same
        illustration remains proportionally identical at every resolution.
        """
        canvas.delete("all")
        scale = float(size) / 88.0

        def xy(*values):
            return tuple(value * scale for value in values)

        # Outer projection rings and calibration marks.
        canvas.create_oval(*xy(7, 7, 81, 81), outline="#1B7890", width=max(1, scale))
        canvas.create_arc(*xy(12, 12, 76, 76), start=205, extent=130,
                          style="arc", outline="#39D7E8", width=max(1, scale))
        canvas.create_arc(*xy(12, 12, 76, 76), start=25, extent=130,
                          style="arc", outline="#39D7E8", width=max(1, scale))

        # Head silhouette, neck and shoulders.
        canvas.create_oval(*xy(31, 20, 57, 49), outline="#8CECF3",
                           width=max(1, 1.4 * scale))
        canvas.create_arc(*xy(35, 27, 53, 45), start=205, extent=130,
                          style="arc", outline="#39D7E8", width=max(1, scale))
        canvas.create_line(*xy(35, 49, 35, 58, 26, 64),
                           fill="#8CECF3", width=max(1, scale))
        canvas.create_line(*xy(53, 49, 53, 58, 62, 64),
                           fill="#8CECF3", width=max(1, scale))
        canvas.create_arc(*xy(24, 52, 64, 78), start=20, extent=140,
                          style="arc", outline="#8CECF3", width=max(1, 1.4 * scale))

        # Symmetric scan lines and side markers.
        canvas.create_line(*xy(17, 34, 27, 34), fill="#39D7E8", width=max(1, scale))
        canvas.create_line(*xy(61, 34, 71, 34), fill="#39D7E8", width=max(1, scale))
        canvas.create_line(*xy(18, 45, 27, 45), fill="#1B7890", width=max(1, scale))
        canvas.create_line(*xy(61, 45, 70, 45), fill="#1B7890", width=max(1, scale))
        canvas.create_line(*xy(44, 10, 44, 16), fill="#39D7E8", width=max(1, scale))
        canvas.create_line(*xy(44, 72, 44, 78), fill="#39D7E8", width=max(1, scale))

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
            self._expand_orb()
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
        """Close ALFRED completely rather than merely collapsing the orb."""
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
        self.root.overrideredirect(False)
        self.root.wm_attributes("-topmost", False)
        # The orb uses a transparent colour key on Windows. Disable it for
        # the normal workspace so dark panels are not cut out of the window.
        self._set_orb_transparency(False)
        self.root.minsize(
            min(850, max(1, self.root.winfo_screenwidth() - 24)),
            min(580, max(1, self.root.winfo_screenheight() - 48)),
        )
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        width = min(1100, max(1, screen_width - 48))
        height = min(740, max(1, screen_height - 72))
        self._set_window_geometry(width, height)
        self.root.lift()
        self.root.focus_force()
        self._style_titlebar()
        # Windows rebuilds the frame after overrideredirect(False); style it again.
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
        for k, shade in ((0.46, "#0f4f6e"), (0.32, "#1b9cc0"), (0.18, "#e9fdff")):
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
        """Workspace: HUD navigation bar, orb stage, comms log and composer."""
        tk, F = self.tk, self.fonts
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_rowconfigure(0, weight=1)
        shell = tk.Frame(self.root, bg=self.BACKGROUND)
        shell.grid(row=0, column=0, sticky="nsew")
        shell.grid_columnconfigure(0, weight=1)
        shell.grid_rowconfigure(3, weight=1)
        shell.bind("<Configure>", self._shell_resized)

        # Navigation bar.
        nav = tk.Frame(shell, bg=self.SIDEBAR)
        nav.grid(row=0, column=0, sticky="ew")
        brand = tk.Frame(nav, bg=self.SIDEBAR)
        brand.pack(side="left", padx=(20, 20), pady=8)
        mark = tk.Canvas(brand, width=34, height=34, bg=self.SIDEBAR,
                         highlightthickness=0)
        mark.pack(side="left", padx=(0, 10))
        self._draw_brand_mark(mark, 34)
        tk.Label(brand, text="ALFRED", bg=self.SIDEBAR, fg=self.TEXT,
                 font=F.d(14, True)).pack(side="left")
        tk.Frame(nav, bg=self.BORDER, width=1, height=26).pack(side="left", padx=(0, 6))
        self._nav_button(nav, "New chat", self._new_chat)
        self._nav_button(nav, "Screen", self._screen_action)
        self._nav_button(nav, "Memory", self._memory_action)
        self._nav_button(nav, "Files", self._find_file_action)
        self._nav_button(nav, "Apps", self._list_apps_action)
        orb_button = tk.Button(
            nav, text="ORB", command=self._collapse_to_orb, bg=self.SIDEBAR,
            fg=self.ACCENT, activebackground=self.PANEL_LIGHT,
            activeforeground=self.TEXT, relief="flat", bd=0, padx=14, pady=6,
            highlightthickness=1, highlightbackground=self.BORDER,
            font=F.l(10), cursor="hand2")
        orb_button.pack(side="right", padx=16)
        clock = tk.Frame(nav, bg=self.SIDEBAR)
        clock.pack(side="right", padx=(0, 6))
        tk.Label(clock, textvariable=self.clock_text, bg=self.SIDEBAR,
                 fg=self.ACCENT, font=F.m(14)).pack(anchor="e")
        tk.Label(clock, textvariable=self.date_text, bg=self.SIDEBAR,
                 fg=self.MUTED, font=F.l(8)).pack(anchor="e")

        # Animated rail under the navigation bar.
        self._rail = tk.Canvas(shell, height=7, bg=self.BACKGROUND,
                               highlightthickness=0)
        self._rail.grid(row=1, column=0, sticky="ew")
        self._rail_sweep = None
        self._rail.bind("<Configure>", self._rail_resized)

        # Orb stage.
        self._stage_canvas = tk.Canvas(shell, height=236, bg=self.BACKGROUND,
                                       highlightthickness=0)
        self._stage_canvas.grid(row=2, column=0, sticky="ew", padx=18, pady=(8, 8))
        self.stage = HudStage(self._stage_canvas, F, PALETTE, boot=True)
        self._stage_canvas.bind("<Configure>", self._stage_resized)
        self.stage.set_info(engine=self.mode.get().upper())

        # Comms log.
        chat = HudFrame(tk, shell, PALETTE, title="// COMMS LOG", title_font=F.l(10))
        chat.grid(row=3, column=0, sticky="nsew", padx=18, pady=(0, 8))
        self._build_engine_selector(chat.header)
        transcript_frame = tk.Frame(chat.body, bg=self.PANEL)
        transcript_frame.pack(fill="both", expand=True, padx=14, pady=(8, 10))
        transcript_frame.grid_columnconfigure(0, weight=1)
        transcript_frame.grid_rowconfigure(0, weight=1)
        self.transcript = tk.Text(
            transcript_frame, wrap="word", state="disabled", bg=self.PANEL,
            fg=self.TEXT, insertbackground=self.TEXT, relief="flat",
            borderwidth=0, highlightthickness=0, padx=8, pady=6,
            font=F.b(13), spacing1=3, spacing3=6, selectbackground="#1d5873",
            cursor="arrow")
        self.transcript.grid(row=0, column=0, sticky="nsew")
        # A thin canvas scrollbar avoids Windows' bright system arrows.
        scrollbar = tk.Canvas(transcript_frame, width=8, bg=self.PANEL,
                              highlightthickness=0, bd=0)
        scrollbar.grid(row=0, column=1, sticky="ns", padx=(5, 0))

        def draw_scroll(first, last):
            scrollbar.delete("all")
            h = max(1, scrollbar.winfo_height())
            if float(last) - float(first) < 0.999:
                scrollbar.create_line(4, float(first) * h + 2, 4, float(last) * h - 2,
                                      fill=self.ACCENT_DARK, width=3, capstyle="round")

        def scroll_click(event):
            h = max(1, scrollbar.winfo_height())
            self.transcript.yview_moveto(max(0, min(1, event.y / h)))

        scrollbar.bind("<Button-1>", scroll_click)
        scrollbar.bind("<B1-Motion>", scroll_click)
        self.transcript.configure(yscrollcommand=draw_scroll)
        self._configure_transcript_tags()

        # Composer.
        composer_shell = HudFrame(tk, shell, PALETTE, chamfer=10, pad=7,
                                  plate=self.SIDEBAR)
        composer_shell.outer.configure(height=108)
        composer_shell.grid(row=4, column=0, sticky="ew", padx=18, pady=(0, 4))
        top = tk.Frame(composer_shell.body, bg=self.SIDEBAR)
        top.pack(fill="x", padx=12, pady=(8, 0))
        tk.Label(top, textvariable=self.compose_text, bg=self.SIDEBAR,
                 fg=self.MUTED, font=F.l(9)).pack(side="left")
        tk.Label(top, text="ENTER TO SEND", bg=self.SIDEBAR, fg=self.BORDER,
                 font=F.l(9)).pack(side="right")
        row = tk.Frame(composer_shell.body, bg=self.SIDEBAR)
        row.pack(fill="x", padx=12, pady=(5, 8))
        row.grid_columnconfigure(1, weight=1)
        tk.Label(row, text="»", bg=self.SIDEBAR, fg=self.ACCENT,
                 font=F.l(20)).grid(row=0, column=0, padx=(0, 8))
        self.input = tk.Entry(
            row, bg=self.PANEL_LIGHT, fg=self.TEXT, insertbackground=self.ACCENT,
            relief="flat", bd=0, font=F.m(13), highlightthickness=1,
            highlightbackground=self.BORDER, highlightcolor=self.ACCENT)
        self.input.grid(row=0, column=1, sticky="ew", ipady=8, padx=(0, 10))
        self.input.bind("<Return>", self._send_message)
        self.input.bind("<KeyRelease>", self._input_activity)
        self.send_button = tk.Button(
            row, text="SEND  »", command=self._send_message, bg=self.ACCENT,
            fg="#00161d", activebackground=PALETTE.accent_soft,
            activeforeground="#00161d", disabledforeground="#2d6a79",
            relief="flat", bd=0, highlightthickness=0, font=F.l(12),
            padx=20, pady=6, cursor="hand2")
        self.send_button.grid(row=0, column=2)

        # Status bar.
        status_bar = tk.Frame(shell, bg=self.BACKGROUND)
        status_bar.grid(row=5, column=0, sticky="ew", padx=22, pady=(0, 6))
        tk.Label(status_bar, textvariable=self.status, bg=self.BACKGROUND,
                 fg=self.MUTED, font=F.m(9)).pack(side="left")
        tk.Label(status_bar, text="ALFRED  ·  DHARANI DHARAN K.S.",
                 bg=self.BACKGROUND, fg=self.BORDER, font=F.l(9)).pack(side="right")
        tk.Label(status_bar, textvariable=self.latency_text, bg=self.BACKGROUND,
                 fg=self.MUTED, font=F.m(9)).pack(side="right", padx=18)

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
        t.tag_configure("code_block", foreground="#bfeaf7", background="#06101b",
                        font=F.m(11), lmargin1=22, lmargin2=22, rmargin=10,
                        spacing1=3, spacing3=5)
        t.tag_configure("list_marker", foreground=self.ACCENT, font=F.l(13))
        t.tag_configure("separator", foreground=self.BORDER)
        t.tag_configure("unrevealed", elide=True)
        t.tag_configure("cursor", foreground=self.ACCENT, font=F.m(13))

    def _shell_resized(self, event):
        """Shrink the orb stage on short windows so the chat keeps its space."""
        wanted = 150 if event.height < 650 else 236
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
        self._sent_at = time.perf_counter()
        self._set_busy(True)
        threading.Thread(
            target=self._process_message,
            args=(message, self.mode.get()),
            daemon=True,
        ).start()
        return "break"

    def _process_message(self, message, mode):
        try:
            response = self._handle_command(message, mode)
            if response is None:
                from ai_engine.ai_router import ask_ai, classify_task
                from computer.screen_context import (
                    is_screen_related_request,
                    build_screen_context_prompt,
                )
                if is_screen_related_request(message):
                    if mode == "cloud":
                        self.messages.put(("route", "privacy"))
                        response = (
                            "I keep screen content local for privacy. Switch to Auto "
                            "or Local mode before asking about the current page or app."
                        )
                    else:
                        from computer.screen_understanding import understand_screen
                        screen_report = understand_screen()
                        contextual_message = build_screen_context_prompt(
                            message, screen_report
                        )
                        self.messages.put(("route", "local"))
                        response = ask_ai(
                            contextual_message, model="local",
                            on_chunk=lambda chunk: self.messages.put(("chunk", chunk)),
                        )
                else:
                    route = classify_task(message) if mode == "auto" else mode
                    self.messages.put(("route", route))
                    response = ask_ai(
                        message, model=mode,
                        on_chunk=lambda chunk: self.messages.put(("chunk", chunk)),
                    )
            else:
                self.messages.put(("route", "command"))
            self.messages.put(("response", str(response)))
            self._refresh_memory_count()
        except Exception as error:
            self.messages.put(("error", f"{type(error).__name__}: {error}"))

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
        lowered = message.casefold().strip()

        if lowered in ("mode", "show mode"):
            return "Current AI mode: " + (current_mode or "auto").upper() + "."
        if lowered.startswith("mode "):
            requested = lowered.split()
            if len(requested) != 2 or requested[1] not in ("auto", "local", "cloud"):
                return "Choose one AI mode: auto, local, or cloud."
            self.messages.put(("mode", requested[1]))
            return f"{requested[1].upper()} mode selected."

        if lowered in ("voice on", "start voice", "enable voice"):
            return "Voice controls are not part of this desktop interface yet. The existing terminal voice mode remains available with python main.py."
        if lowered in ("list apps", "list applications", "installed apps"):
            from computer.app_discovery import discover_all_applications
            applications = discover_all_applications()
            if not applications:
                return "No Start Menu or Windows-registered applications were found."
            shown = applications[:100]
            result = "\n".join(f"• {name}" for name in shown)
            if len(applications) > len(shown):
                result += f"\n…and {len(applications) - len(shown)} more application(s)."
            return result

        if lowered == "find target" or lowered.startswith("find target "):
            query = message[len("find target"):].strip().strip('"')
            if not query:
                return "Enter the name of the visible screen target to find."
            from computer.screen_targets import identify_targets
            from computer.screen_understanding import understand_screen
            result = identify_targets(understand_screen(), query)
            if not result["candidates"]:
                return f"I couldn't find '{query}' on the current screen."
            lines = []
            for item in result["candidates"]:
                bounds = item.get("bounds")
                position = (
                    f" at ({bounds['center_x']}, {bounds['center_y']})"
                    if bounds else ""
                )
                lines.append(
                    f"• {item['name']} [{item['source']}, {item['type'] or 'text'}]{position}"
                )
            if result["ambiguous"]:
                lines.append("Multiple equally ranked matches were found; please be more specific.")
            lines.append("Read-only identification; no control was activated.")
            return "\n".join(lines)

        if lowered == "understand screen":
            from computer.screen_understanding import understand_screen
            from computer.screen_explanation import explain_screen
            return explain_screen(understand_screen())
        if lowered == "read screen":
            from computer.screen_vision import read_screen_layout
            layout = read_screen_layout()
            if not layout["lines"]:
                return "I couldn't detect readable text on the screen."
            return "\n".join(
                f"({line['left']}, {line['top']}) {line['text']}"
                for line in layout["lines"][:60]
            )
        if lowered == "list windows":
            from computer.ui_inspection import list_windows
            windows = list_windows()
            return "\n".join(f"• {item['title']}" for item in windows) if windows else "No titled visible windows were found."
        if lowered == "inspect window":
            return "Enter the exact window title, or use 'inspect active window'."
        if lowered == "inspect active window":
            from computer.ui_inspection import inspect_window
            result = inspect_window()
            return (
                f"{result['window']} · {result['control_count']} accessible controls\n"
                + "\n".join(
                    f"• {control['control_type']}: {control['name'] or '(unnamed)'}"
                    for control in result["controls"]
                )
            )
        if lowered.startswith("inspect window "):
            from computer.ui_inspection import inspect_window
            title = message[len("inspect window "):].strip().strip('"')
            if not title:
                return "Enter a window title, or choose inspect active window."
            result = inspect_window(title)
            return (
                f"{result['window']} · {result['control_count']} accessible controls\n"
                + "\n".join(
                    f"• {control['control_type']}: {control['name'] or '(unnamed)'}"
                    for control in result["controls"]
                )
            )
        if lowered == "find text" or lowered.startswith("find text "):
            phrase = message[len("find text"):].strip()
            if not phrase:
                return "Enter the text you want me to find on the screen."
            from computer.screen_vision import find_text_on_screen
            matches = find_text_on_screen(phrase)
            return "\n".join(
                f"({line['left']}, {line['top']}) {line['text']}"
                for line in matches
            ) if matches else f"I couldn't find '{phrase}' on the screen."
        if (
            lowered in ("find file", "search file", "search files")
            or lowered.startswith(("find file ", "search file ", "search files "))
        ):
            from computer.file_access import FileAccessError, search_files
            parts = message.split(maxsplit=2)
            query = parts[2].strip() if len(parts) == 3 else ""
            if not query:
                return "Enter part of the file name you want me to find."
            try:
                matches = search_files(query)
                return "\n".join(matches) if matches else "No matching files were found."
            except FileAccessError as error:
                return str(error)
        if lowered == "find folder" or lowered.startswith("find folder "):
            query = message[len("find folder"):].strip().strip('"')
            if not query:
                return "Enter part of the folder name you want me to find."
            from computer.item_discovery import find_items
            matches = find_items(query, kind="folder", partial=True)
            if not matches:
                return "No matching folders were found in the searched locations."
            return "\n".join(str(path) for path in matches)

        if lowered == "read file" or lowered.startswith("read file "):
            from computer.file_access import FileAccessError, read_text_file
            path = message[len("read file"):].strip().strip('"')
            if not path:
                return "Provide the full path of the text file to read."
            try:
                return read_text_file(path)
            except FileAccessError as error:
                return str(error)
        if lowered == "open file" or lowered.startswith("open file "):
            from computer.file_access import FileAccessError, open_file
            path = message[len("open file"):].strip().strip('"')
            if not path:
                return "Provide the full path of the file to open."
            try:
                return open_file(path)
            except FileAccessError as error:
                return str(error)
        if lowered.startswith(("open ", "launch ", "start ")):
            from computer.launch_targets import open_target
            # lowered is already casefold()+strip()'d, so reaching this branch
            # guarantees message has a real second token; this length check is
            # defensive only, kept so a future caller of _handle_command that
            # skips that normalization (tests, a new entry point) can't hit an
            # unpack crash here the way main.py once guarded against.
            parts = message.split(maxsplit=1)
            app_name = parts[1].strip() if len(parts) == 2 else ""
            if not app_name:
                return "Please provide an application name, e.g. 'open notepad'."
            return open_target(app_name)
        if lowered in ("memories", "my memories"):
            from memory.long_term_memory import get_memories
            return format_memory_records(get_memories())
        if lowered.startswith("memories "):
            from memory.long_term_memory import get_memories, MEMORY_CATEGORIES
            category = lowered.split(maxsplit=1)[1]
            if category not in MEMORY_CATEGORIES:
                return "Unknown memory category. Available: " + ", ".join(MEMORY_CATEGORIES)
            return format_memory_records(get_memories(category=category))
        if lowered.startswith("remember:"):
            from memory.long_term_memory import save_memory
            information = message[len("remember:"):].strip()
            return save_memory(information) if information else "Tell me what to remember."
        if lowered.startswith("remember "):
            from memory.long_term_memory import save_memory, MEMORY_CATEGORIES
            category, separator, information = message[len("remember "):].partition(":")
            if not separator:
                return "Use: remember category: information"
            category = category.strip().casefold()
            if category not in MEMORY_CATEGORIES:
                return "Available categories: " + ", ".join(MEMORY_CATEGORIES)
            return save_memory(information.strip(), category=category)
        if lowered.startswith("forget:"):
            from memory.long_term_memory import delete_memory
            memory_id = message[len("forget:"):].strip()
            try:
                deleted = delete_memory(int(memory_id))
            except ValueError:
                return "Provide a valid memory ID, for example: forget: 12"
            return "Memory deleted successfully." if deleted else "That memory ID was not found."
        if lowered == "memory history":
            from memory.long_term_memory import get_memory_history
            history = get_memory_history()
            return "\n\n".join(
                f"Memory #{row[0]} · {row[2]} · {row[3]}\n{row[1]}"
                for row in history
            ) if history else "There are no archived memory versions."
        if lowered == "find icon" or lowered.startswith("find icon "):
            template_name = message[len("find icon"):].strip().strip('"')
            if not template_name:
                return "Tell me the exact name of the icon reference image."
            from computer.visual_detection import find_template_on_screen
            result = find_template_on_screen(template_name)
            if result["found"]:
                center = result["center"]
                return (
                    f"Found {result['template']} at ({center['x']}, {center['y']}) "
                    f"with {result['confidence']:.0%} confidence. I did not click it."
                )
            return (
                f"No reliable match for {result['template']}. "
                f"Best confidence: {result['confidence']:.0%}."
            )
        return None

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
        try:
            while True:
                kind, message = self.messages.get_nowait()
                if kind == "mode":
                    self.mode.set(message)
                    self.status.set(f"AI MODE · {message.upper()}")
                    self._append_message("PRIVACY", mode_notice(message), "system")
                    continue
                if kind == "route":
                    self.stage.set_info(route=str(message).upper())
                    continue
                if kind == "memory_count":
                    self._memory_count = message
                    self.stage.set_info(memory=self._memory_text())
                    continue
                if kind == "diagnostics":
                    self._diagnostics = message
                    for _label, _status, _level, extra in message:
                        if extra is not None:
                            self._memory_count = extra
                            self.stage.set_info(memory=self._memory_text())
                    continue
                if kind == "chunk":
                    self._stream_chunk(message)
                    continue
                streamed = self._end_stream()
                if self._sent_at is not None:
                    self.latency_text.set(
                        f"LAST RESPONSE  {time.perf_counter() - self._sent_at:.1f} s")
                    self._sent_at = None
                if kind == "response":
                    # Text that already streamed in live is not typed out again.
                    self._append_message(
                        "ALFRED", message, "assistant", animate=not streamed)
                else:
                    self._append_message("SYSTEM  /  FAULT", message, "alert")
                self._set_busy(False)
                if kind != "response":
                    self._flash_alert()
        except queue.Empty:
            pass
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
