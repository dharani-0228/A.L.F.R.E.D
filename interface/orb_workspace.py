"""ALFRED's compact-orb and chat-first workspace interface.

The UI is presentation only. Commands, AI routing, voice, and system metrics
are delegated to the existing shared ALFRED API in interface.web_ui.
"""

from __future__ import annotations

import math
import threading
import time
import tkinter as tk
from tkinter import ttk
from typing import Any

from interface.web_ui import Api


BG = "#020914"
PANEL = "#061322"
PANEL_ALT = "#081a2b"
PANEL_HI = "#0b2033"
LINE = "#164166"
LINE_BRIGHT = "#55d9ff"
TEXT = "#e5f5ff"
MUTED = "#7398b5"
DIM = "#385b79"
CYAN = "#55d9ff"
BLUE = "#258eff"
AMBER = "#ffc75e"
GREEN = "#43df91"
TRANSPARENT_KEY = "#010203"

ORB_STATES = ("idle", "thinking", "responding", "alert")
STATE_LABELS = {
    "idle": "IDLE",
    "thinking": "THINKING",
    "responding": "RESPONDING",
    "alert": "ALERT",
}
STATE_HINTS = {
    "idle": "Calm and ready",
    "thinking": "Processing your request",
    "responding": "Delivering a response",
    "alert": "Attention required",
}
STATE_COLORS = {
    "idle": CYAN,
    "thinking": "#55bfff",
    "responding": "#a6eaff",
    "alert": AMBER,
}


def normalize_orb_state(state: str) -> str:
    """Return one of the four supported visual states."""
    value = str(state or "").strip().casefold()
    return value if value in ORB_STATES else "idle"


def format_uptime(seconds: float) -> str:
    """Format a session duration as HH:MM:SS or Nd HH:MM."""
    total = max(0, int(seconds))
    days, remainder = divmod(total, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, _ = divmod(remainder, 60)
    if days:
        return f"{days}d {hours:02d}:{minutes:02d}"
    secs = total % 60
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_percent(value: Any) -> str:
    """Format a numeric percentage safely, without inventing a reading."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "--"
    if not math.isfinite(number):
        return "--"
    return f"{max(0.0, min(100.0, number)):.0f}%"


def _hex_mix(first: str, second: str, amount: float) -> str:
    """Blend two six-digit hexadecimal colours."""
    ratio = max(0.0, min(1.0, amount))
    first_hex = first.removeprefix("#")
    second_hex = second.removeprefix("#")
    a = tuple(int(first_hex[index:index + 2], 16) for index in (0, 2, 4))
    b = tuple(int(second_hex[index:index + 2], 16) for index in (0, 2, 4))
    values = [round(x + (y - x) * ratio) for x, y in zip(a, b)]
    return "#" + "".join(f"{value:02x}" for value in values)


class AlfredOrbWorkspace:
    """Tkinter shell with a floating orb and a full chat-first workspace."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.api = Api()
        self.state = "idle"
        self.animation_phase = 0.0
        self._busy = False
        self._closing = False
        self._transitioning = False
        self._last_message_id = 0
        self._last_activity_id = 0
        self._last_health_poll = 0.0
        self._last_latency_ms: float | None = None
        self._last_manual_state = 0.0
        self._workspace_open = False
        self._voice_enabled = False
        self._last_route = "AWAITING"
        self._cached_status: dict[str, Any] = {}
        self._meter_canvases: dict[str, tk.Canvas] = {}
        self._meter_values: dict[str, float | None] = {"cpu": None, "ram": None}

        self.root.title("ALFRED")
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.shutdown)
        self.root.bind("<Control-q>", lambda _event: self.shutdown())
        self.root.bind("<Escape>", self._escape_to_orb)

        self.show_orb()
        self.root.after(800, self._poll_runtime)
        self.root.after(70, self._animate)

    # ------------------------------------------------------------------
    # Window modes
    # ------------------------------------------------------------------
    def _screen_size(self) -> tuple[int, int]:
        return max(800, self.root.winfo_screenwidth()), max(600, self.root.winfo_screenheight())

    def _make_floating_window(self) -> None:
        self._workspace_open = False
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=TRANSPARENT_KEY)
        try:
            self.root.wm_attributes("-transparentcolor", TRANSPARENT_KEY)
        except tk.TclError:
            # Some desktop compositors do not support colour-key transparency.
            self.root.configure(bg=BG)
        width = height = 190
        screen_width, screen_height = self._screen_size()
        x = max(0, screen_width - width - 28)
        y = max(0, screen_height - height - 72)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(width, height)

    def show_orb(self) -> None:
        """Show the compact, always-on-top launcher orb."""
        self._clear_window()
        self._make_floating_window()
        key = self.root.cget("bg")
        canvas = tk.Canvas(
            self.root, width=190, height=190, bg=key,
            highlightthickness=0, bd=0, cursor="hand2",
        )
        canvas.pack(fill="both", expand=True)
        canvas.bind("<Button-1>", lambda _event: self.show_workspace())
        self.orb_canvas = canvas
        canvas.create_text(
            95, 178, text="ALFRED", fill=CYAN,
            font=("Consolas", 8, "bold"), tags=("orb-click",),
        )
        canvas.tag_bind("orb-click", "<Button-1>", lambda _event: self.show_workspace())

    def _animate_geometry(self, start, end, on_complete) -> None:
        """Interpolate window bounds for a short, smooth orb transition."""
        steps = 13

        def animate(step: int) -> None:
            if self._closing:
                self._transitioning = False
                return
            progress = step / steps
            eased = 1 - (1 - progress) ** 3
            width = round(start[0] + (end[0] - start[0]) * eased)
            height = round(start[1] + (end[1] - start[1]) * eased)
            x = round(start[2] + (end[2] - start[2]) * eased)
            y = round(start[3] + (end[3] - start[3]) * eased)
            try:
                self.root.geometry(f"{width}x{height}+{x}+{y}")
            except tk.TclError:
                self._transitioning = False
                return
            if step < steps:
                self.root.after(16, lambda: animate(step + 1))
            else:
                on_complete()

        self.root.after(0, lambda: animate(1))

    def show_workspace(self) -> None:
        """Expand the floating launcher into the full workspace."""
        if self._workspace_open or self._transitioning:
            return
        start_x = self.root.winfo_x()
        start_y = self.root.winfo_y()
        start = (190, 190, start_x, start_y)
        width, height = self._screen_size()
        end = (width, height, 0, 0)

        self._clear_window()
        self._workspace_open = True
        self._transitioning = True
        # Both modes use a frameless window; the workspace has its own HUD header.
        self.root.overrideredirect(True)
        try:
            self.root.wm_attributes("-transparentcolor", "")
        except tk.TclError:
            pass
        self.root.configure(bg=BG)
        self.root.attributes("-topmost", False)
        self.root.minsize(190, 190)
        self.root.geometry(f"190x190+{start_x}+{start_y}")
        self._build_workspace()

        def expanded() -> None:
            self._transitioning = False
            self.root.minsize(800, 600)
            self.root.focus_force()
            self._refresh_all()

        self._animate_geometry(start, end, expanded)

    def minimize_to_orb(self) -> None:
        """Collapse the workspace back into the floating orb."""
        if self._closing or not self._workspace_open or self._transitioning:
            return
        self._transitioning = True
        width = max(190, self.root.winfo_width())
        height = max(190, self.root.winfo_height())
        start = (width, height, self.root.winfo_x(), self.root.winfo_y())
        screen_width, screen_height = self._screen_size()
        end = (190, 190, max(0, screen_width - 218), max(0, screen_height - 262))

        def collapsed() -> None:
            self._transitioning = False
            self.show_orb()

        self.root.minsize(190, 190)
        self._animate_geometry(start, end, collapsed)

    def _escape_to_orb(self, _event=None):
        if self._workspace_open:
            self.minimize_to_orb()

    def _clear_window(self) -> None:
        for child in self.root.winfo_children():
            child.destroy()

    def shutdown(self) -> None:
        """Stop voice capture and close the application cleanly."""
        if self._closing:
            return
        self._closing = True
        try:
            self.api.close_window()
        except Exception:
            pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # Reusable presentation helpers
    # ------------------------------------------------------------------
    def _frame(self, parent, *, bg=PANEL, **kwargs):
        return tk.Frame(parent, bg=bg, **kwargs)

    def _label(self, parent, text, *, fg=TEXT, size=10, bold=False, bg=PANEL, **kwargs):
        weight = "bold" if bold else "normal"
        return tk.Label(
            parent, text=text, fg=fg, bg=bg,
            font=("Segoe UI", size, weight), **kwargs,
        )

    def _mono(self, parent, text, *, fg=MUTED, size=9, bold=False, bg=PANEL, **kwargs):
        weight = "bold" if bold else "normal"
        return tk.Label(
            parent, text=text, fg=fg, bg=bg,
            font=("Consolas", size, weight), **kwargs,
        )

    def _button(self, parent, text, command, *, primary=False, small=False, fg=None):
        colour = CYAN if primary else (fg or TEXT)
        background = "#0b3552" if primary else PANEL_ALT
        return tk.Button(
            parent, text=text, command=command,
            bg=background, fg=colour,
            activebackground="#12486b", activeforeground="#ffffff",
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground=LINE, highlightcolor=LINE_BRIGHT,
            padx=11 if small else 15, pady=6 if small else 9,
            cursor="hand2",
            font=("Consolas", 8 if small else 9, "bold"),
        )

    def _panel(self, parent, title: str, *, bg=PANEL):
        outer = tk.Frame(parent, bg=LINE, padx=1, pady=1)
        inner = tk.Frame(outer, bg=bg)
        inner.pack(fill="both", expand=True)
        header = tk.Frame(inner, bg=bg)
        header.pack(fill="x", padx=12, pady=(10, 7))
        self._mono(header, title.upper(), fg=CYAN, size=9, bold=True).pack(side="left")
        tk.Frame(inner, bg=LINE, height=1).pack(fill="x", padx=10)
        return outer, inner

    # ------------------------------------------------------------------
    # Workspace layout
    # ------------------------------------------------------------------
    def _build_workspace(self) -> None:
        self.root.grid_rowconfigure(1, weight=1)
        self.root.grid_columnconfigure(0, weight=0, minsize=248)
        self.root.grid_columnconfigure(1, weight=1, minsize=420)
        self.root.grid_columnconfigure(2, weight=0, minsize=322)

        self._build_header()
        self._build_left_column()
        self._build_centre_stage()
        self._build_chat_panel()
        self._build_composer()

    def _build_header(self) -> None:
        header = self._frame(self.root, bg="#030e1a", height=62)
        header.grid(row=0, column=0, columnspan=3, sticky="nsew")
        header.grid_propagate(False)
        header.grid_columnconfigure(0, weight=1)
        header.grid_columnconfigure(1, weight=1)
        header.grid_columnconfigure(2, weight=1)

        brand = self._frame(header, bg="#030e1a")
        brand.grid(row=0, column=0, sticky="w", padx=18)
        dot = self._frame(brand, bg=GREEN, width=9, height=9)
        dot.pack(side="left", padx=(0, 9))
        dot.pack_propagate(False)
        self._label(brand, "ALFRED", bg="#030e1a", size=14, bold=True).pack(side="left")
        self._mono(brand, "ONLINE", fg=GREEN, bg="#030e1a", size=8, bold=True).pack(side="left", padx=10)

        metrics = self._frame(header, bg="#030e1a")
        metrics.grid(row=0, column=1)
        self.latency_label = self._mono(metrics, "LATENCY  --", fg=CYAN, bg="#030e1a", size=8)
        self.latency_label.pack(side="left", padx=9)
        self.uptime_label = self._mono(metrics, "UPTIME  00:00:00", bg="#030e1a", size=8)
        self.uptime_label.pack(side="left", padx=9)
        self.alerts_label = self._mono(metrics, "ALERTS  0", fg=AMBER, bg="#030e1a", size=8)
        self.alerts_label.pack(side="left", padx=9)

        actions = self._frame(header, bg="#030e1a")
        actions.grid(row=0, column=2, sticky="e", padx=14)
        self.mode_var = tk.StringVar(value="AUTO")
        mode = ttk.Combobox(
            actions, textvariable=self.mode_var, values=("AUTO", "LOCAL", "CLOUD"),
            state="readonly", width=7, justify="center",
        )
        mode.pack(side="left", padx=(0, 10))
        mode.bind("<<ComboboxSelected>>", self._on_mode_selected)
        self._button(actions, "TURN INTO ORB", self.minimize_to_orb, small=True).pack(side="left")
        self._button(actions, "×", self.shutdown, small=True, fg=AMBER).pack(side="left", padx=(7, 0))

        tk.Frame(self.root, bg=LINE, height=1).grid(row=0, column=0, columnspan=3, sticky="sew")

    def _build_left_column(self) -> None:
        left = self._frame(self.root, bg="#030f1c")
        left.grid(row=1, column=0, sticky="nsew", padx=(12, 7), pady=12)
        left.grid_rowconfigure(1, weight=1)
        left.grid_columnconfigure(0, weight=1)

        outer, panel = self._panel(left, "System monitoring")
        outer.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        for key, title in (("cpu", "CPU USAGE"), ("ram", "RAM USAGE")):
            row = self._frame(panel, bg=PANEL)
            row.pack(fill="x", padx=12, pady=(6, 3))
            self._mono(row, title, fg=MUTED, size=8).pack(side="left")
            value_label = self._mono(row, "--", fg=TEXT, size=12, bold=True)
            value_label.pack(side="right")
            meter = tk.Canvas(panel, height=8, bg=PANEL, highlightthickness=0, bd=0)
            meter.pack(fill="x", padx=12, pady=(0, 7))
            self._meter_canvases[key] = meter
            if key == "cpu":
                self.cpu_value_label = value_label
            else:
                self.ram_value_label = value_label

        outer, log_panel = self._panel(left, "System log")
        outer.grid(row=1, column=0, sticky="nsew")
        log_wrap = self._frame(log_panel, bg=PANEL)
        log_wrap.pack(fill="both", expand=True, padx=8, pady=8)
        self.log_text = tk.Text(
            log_wrap, height=12, bg=PANEL, fg="#a7c9df",
            insertbackground=CYAN, relief="flat", bd=0,
            font=("Consolas", 8), wrap="word", padx=4, pady=4,
            state="disabled", highlightthickness=0,
        )
        scrollbar = ttk.Scrollbar(log_wrap, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.log_text.tag_configure("time", foreground=CYAN)
        self.log_text.tag_configure("error", foreground=AMBER)
        self.log_text.tag_configure("success", foreground=GREEN)

    def _build_centre_stage(self) -> None:
        centre = self._frame(self.root, bg=BG)
        centre.grid(row=1, column=1, sticky="nsew", padx=8, pady=12)
        centre.grid_rowconfigure(1, weight=1)
        centre.grid_columnconfigure(0, weight=1)

        title = self._frame(centre, bg=BG)
        title.grid(row=0, column=0, sticky="ew", pady=(2, 0))
        self._mono(title, "PERSONAL AI ASSISTANT", fg=MUTED, size=8).pack()
        self._label(title, "How may I assist you?", bg=BG, size=16, bold=True).pack(pady=(4, 0))

        self.orb_canvas = tk.Canvas(
            centre, bg=BG, highlightthickness=0, bd=0,
            width=560, height=430,
        )
        self.orb_canvas.grid(row=1, column=0, sticky="nsew", pady=2)
        self.orb_canvas.bind("<Configure>", lambda _event: self._draw_main_orb())

        state_area = self._frame(centre, bg=BG)
        state_area.grid(row=2, column=0, sticky="ew", pady=(3, 4))
        self.state_title = self._mono(state_area, "IDLE  ·  CALM AND READY", fg=CYAN, size=9, bold=True)
        self.state_title.pack(pady=(0, 9))
        buttons = self._frame(state_area, bg=BG)
        buttons.pack()
        self.state_buttons: dict[str, tk.Button] = {}
        for state in ORB_STATES:
            button = self._button(
                buttons, STATE_LABELS[state], lambda selected=state: self.set_state(selected),
                small=True,
                primary=(state == "idle"),
                fg=AMBER if state == "alert" else None,
            )
            button.pack(side="left", padx=4)
            self.state_buttons[state] = button

        self._mono(
            centre, "DHARANI DHARAN K.S.", fg=DIM, bg=BG, size=7,
        ).grid(row=3, column=0, pady=(6, 0))

    def _build_chat_panel(self) -> None:
        right = self._frame(self.root, bg="#030f1c")
        right.grid(row=1, column=2, sticky="nsew", padx=(7, 12), pady=12)
        right.grid_rowconfigure(0, weight=1)
        right.grid_columnconfigure(0, weight=1)

        outer, panel = self._panel(right, "Conversation")
        outer.grid(row=0, column=0, sticky="nsew")
        header = self._frame(panel, bg=PANEL)
        header.pack(fill="x", padx=12, pady=(0, 7))
        self._mono(header, "CHAT HISTORY", fg=MUTED, size=8).pack(side="left")
        self.chat_count = self._mono(header, "0 MESSAGES", fg=DIM, size=7)
        self.chat_count.pack(side="right")

        chat_wrap = self._frame(panel, bg=PANEL)
        chat_wrap.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.chat_text = tk.Text(
            chat_wrap, bg=PANEL, fg=TEXT, relief="flat", bd=0,
            font=("Segoe UI", 9), wrap="word", padx=8, pady=7,
            state="disabled", highlightthickness=0, spacing1=2, spacing3=8,
        )
        scroll = ttk.Scrollbar(chat_wrap, orient="vertical", command=self.chat_text.yview)
        self.chat_text.configure(yscrollcommand=scroll.set)
        self.chat_text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.chat_text.tag_configure("user", foreground="#9ab6ce", font=("Consolas", 8, "bold"))
        self.chat_text.tag_configure("assistant", foreground=CYAN, font=("Consolas", 8, "bold"))
        self.chat_text.tag_configure("system", foreground=AMBER, font=("Consolas", 8, "bold"))
        self.chat_text.tag_configure("body", foreground=TEXT, lmargin1=5, lmargin2=5)

    def _build_composer(self) -> None:
        footer = self._frame(self.root, bg="#030e1a", height=76)
        footer.grid(row=2, column=0, columnspan=3, sticky="nsew")
        footer.grid_propagate(False)
        tk.Frame(footer, bg=LINE, height=1).pack(fill="x")
        inner = self._frame(footer, bg="#030e1a")
        inner.pack(fill="both", expand=True, padx=18, pady=10)
        self._mono(inner, "READY", fg=GREEN, bg="#030e1a", size=8, bold=True).pack(side="left", padx=(0, 12))
        self.input_var = tk.StringVar()
        self.input_box = tk.Entry(
            inner, textvariable=self.input_var, bg=PANEL_ALT, fg=TEXT,
            insertbackground=CYAN, relief="flat", bd=0,
            font=("Segoe UI", 10), highlightthickness=1,
            highlightbackground=LINE, highlightcolor=CYAN,
        )
        self.input_box.pack(side="left", fill="both", expand=True, ipady=10, padx=(0, 8))
        self.input_box.bind("<Return>", lambda _event: self.send_message())
        self.input_box.insert(0, "")
        self._button(inner, "SEND", self.send_message, primary=True).pack(side="left", padx=(0, 8))
        self.voice_button = self._button(inner, "MIC OFF", self.toggle_voice, fg=CYAN)
        self.voice_button.pack(side="left")
        self.footer_status = self._mono(inner, "LOCAL + CLOUD ROUTING", fg=MUTED, bg="#030e1a", size=7)
        self.footer_status.pack(side="right", padx=(14, 0))

    # ------------------------------------------------------------------
    # Four-state orb renderer
    # ------------------------------------------------------------------
    def set_state(self, state: str) -> None:
        self.state = normalize_orb_state(state)
        self._last_manual_state = time.monotonic()
        self._update_state_controls()
        if self._workspace_open:
            self._draw_main_orb()

    def _update_state_controls(self) -> None:
        colour = STATE_COLORS[self.state]
        self.state_title.configure(
            text=f"{STATE_LABELS[self.state]}  ·  {STATE_HINTS[self.state].upper()}",
            fg=colour,
        )
        for name, button in self.state_buttons.items():
            button.configure(
                bg="#0b3552" if name == self.state else PANEL_ALT,
                fg=STATE_COLORS[name] if name == self.state or name == "alert" else TEXT,
                highlightbackground=colour if name == self.state else LINE,
            )

    def _ellipse_points(self, cx: float, cy: float, rx: float, ry: float, angle: float, steps=72):
        points: list[float] = []
        for index in range(steps + 1):
            theta = 2 * math.pi * index / steps
            x = rx * math.cos(theta)
            y = ry * math.sin(theta)
            px = cx + x * math.cos(angle) - y * math.sin(angle)
            py = cy + x * math.sin(angle) + y * math.cos(angle)
            points.extend((px, py))
        return points

    def _draw_orb(self, canvas: tk.Canvas, *, compact: bool = False) -> None:
        try:
            canvas.delete("all")
            width = max(80, canvas.winfo_width())
            height = max(80, canvas.winfo_height())
            cx, cy = width / 2, height / 2
            scale = min(width, height)
            radius = scale * (0.19 if compact else 0.205)
            colour = AMBER if self.state == "alert" else CYAN
            glow = AMBER if self.state == "alert" else BLUE
            phase = self.animation_phase
            speed = {"idle": 0.18, "thinking": 1.9, "responding": 1.15, "alert": 1.5}[self.state]
            pulse_speed = {"idle": 0.7, "thinking": 2.8, "responding": 3.8, "alert": 3.2}[self.state]
            pulse = 1 + 0.035 * math.sin(phase * pulse_speed)
            core_r = radius * pulse
            halo_r = radius * 1.66

            # Quiet atmosphere and dotted outer halo.
            canvas.create_oval(
                cx - halo_r * 1.45, cy - halo_r * 1.45,
                cx + halo_r * 1.45, cy + halo_r * 1.45,
                fill="", outline=_hex_mix(BG[1:], glow[1:], 0.35), width=1,
            )
            for index in range(64):
                angle = index * math.tau / 64 + phase * (0.04 + speed * 0.08)
                dot_r = halo_r * (1.02 + 0.025 * math.sin(angle * 3))
                x = cx + math.cos(angle) * dot_r
                y = cy + math.sin(angle) * dot_r
                size = 1.1 if index % 2 else 1.7
                canvas.create_oval(x-size, y-size, x+size, y+size, fill=colour, outline="")

            if not compact:
                # Two orbital paths, moving at a different speed and angle.
                canvas.create_line(
                    self._ellipse_points(cx, cy, radius * 2.05, radius * 0.62,
                                         -0.32 + phase * speed * 0.22),
                    fill=colour, width=2, smooth=True,
                )
                canvas.create_line(
                    self._ellipse_points(cx, cy, radius * 1.85, radius * 0.52,
                                         0.88 - phase * speed * 0.29),
                    fill=_hex_mix(colour[1:], "b7f4ff", 0.28),
                    width=1.5, smooth=True,
                )

            # Layered concentric core creates a soft faux-gradient without images.
            for layer in range(16, 0, -1):
                fraction = layer / 16
                fill = _hex_mix("#03152f", glow[1:], 0.22 + (1 - fraction) * 0.62)
                r = core_r * fraction
                canvas.create_oval(cx-r, cy-r, cx+r, cy+r, fill=fill, outline="")
            canvas.create_oval(
                cx-core_r*0.68, cy-core_r*0.68, cx+core_r*0.68, cy+core_r*0.68,
                outline=_hex_mix(colour[1:], "ffffff", 0.35), width=1,
            )
            canvas.create_oval(
                cx-core_r*0.39, cy-core_r*0.43, cx-core_r*0.20, cy-core_r*0.24,
                fill="#ffffff", outline="",
            )

            # Concentric response/alert ripples; thinking shows brighter crossings.
            if self.state in ("responding", "alert"):
                for index in range(3):
                    spread = 1.28 + ((phase * 0.55 + index / 3) % 1.0) * 0.56
                    canvas.create_oval(
                        cx-core_r*spread, cy-core_r*spread,
                        cx+core_r*spread, cy+core_r*spread,
                        outline=colour, width=1,
                    )
            elif self.state == "thinking" and not compact:
                canvas.create_oval(
                    cx-radius*1.45, cy-radius*0.35,
                    cx+radius*1.45, cy+radius*0.35,
                    outline=colour, width=1,
                )

            if not compact:
                # A small holographic platform under the centre orb.
                floor_y = cy + radius * 1.48
                for index in range(3):
                    rx = radius * (1.65 + index * 0.38)
                    ry = radius * (0.16 + index * 0.045)
                    canvas.create_oval(
                        cx-rx, floor_y-ry, cx+rx, floor_y+ry,
                        outline=_hex_mix(colour[1:], "ffffff", 0.12 + index * 0.1),
                        width=1,
                    )

                # Waveform changes with assistant activity.
                wave_y = min(height - 26, floor_y + radius * 0.55)
                bar_count = 27
                for index in range(bar_count):
                    x = cx - (bar_count - 1) * 5 / 2 + index * 5
                    amplitude = 2 + 13 * abs(math.sin(index * 0.42 + phase * pulse_speed))
                    if self.state == "idle":
                        amplitude *= 0.24
                    elif self.state == "thinking":
                        amplitude *= 0.72 + 0.28 * math.sin(phase * 2)
                    elif self.state == "alert":
                        amplitude *= 0.85
                    canvas.create_line(
                        x, wave_y-amplitude, x, wave_y+amplitude,
                        fill=colour, width=2,
                    )
        except tk.TclError:
            return

    def _draw_main_orb(self) -> None:
        if self._workspace_open and hasattr(self, "orb_canvas"):
            self._draw_orb(self.orb_canvas)

    def _animate(self) -> None:
        if self._closing:
            return
        self.animation_phase += 0.075
        if self._workspace_open:
            self._draw_main_orb()
        elif hasattr(self, "orb_canvas"):
            self._draw_orb(self.orb_canvas, compact=True)
        self.root.after(70, self._animate)

    # ------------------------------------------------------------------
    # Runtime, telemetry, conversation and commands
    # ------------------------------------------------------------------
    def _set_text(self, widget: tk.Text, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def _refresh_messages(self, status: dict[str, Any]) -> None:
        messages = status.get("messages", [])
        newest = max((item.get("id", 0) for item in messages), default=0)
        if newest == self._last_message_id:
            return
        self._last_message_id = newest
        if not hasattr(self, "chat_text"):
            return
        self.chat_text.configure(state="normal")
        self.chat_text.delete("1.0", "end")
        for message in messages:
            role = message.get("role", "system")
            tag = role if role in ("user", "assistant", "system") else "system"
            who = str(message.get("who", "SYSTEM")).upper()
            self.chat_text.insert("end", who + "\n", tag)
            self.chat_text.insert("end", str(message.get("text", "")) + "\n\n", "body")
        self.chat_text.configure(state="disabled")
        self.chat_text.see("end")
        if hasattr(self, "chat_count"):
            self.chat_count.configure(text=f"{len(messages)} MESSAGES")

    def _refresh_log(self, status: dict[str, Any]) -> None:
        activity = status.get("recent_activity", [])
        newest = max((item.get("id", 0) for item in activity), default=0)
        if newest == self._last_activity_id or not hasattr(self, "log_text"):
            return
        self._last_activity_id = newest
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        for item in activity[-24:]:
            level = str(item.get("level", "info"))
            tag = "error" if level == "error" else "success" if level == "success" else "time"
            self.log_text.insert("end", f"{item.get('time', '--:--:--')} ", "time")
            self.log_text.insert("end", f"{item.get('label', 'EVENT')}  ", tag)
            self.log_text.insert("end", str(item.get("detail", "")) + "\n", "body")
        self.log_text.configure(state="disabled")
        self.log_text.see("end")

    def _draw_meter(self, key: str, value: float | None) -> None:
        canvas = self._meter_canvases.get(key)
        if canvas is None:
            return
        try:
            canvas.delete("all")
            width = max(1, canvas.winfo_width())
            canvas.create_rectangle(0, 2, width, 7, fill="#10283b", outline="")
            if value is not None:
                fill_width = width * max(0.0, min(100.0, value)) / 100.0
                colour = AMBER if value >= 85 else CYAN if key == "cpu" else GREEN
                canvas.create_rectangle(0, 2, fill_width, 7, fill=colour, outline="")
        except tk.TclError:
            pass

    def _refresh_health(self) -> None:
        result = self.api.get_system_health()
        cpu = result.get("cpu_percent")
        ram = result.get("memory_percent")
        self._meter_values["cpu"] = None if cpu is None else float(cpu)
        self._meter_values["ram"] = None if ram is None else float(ram)
        if hasattr(self, "cpu_value_label"):
            self.cpu_value_label.configure(text=format_percent(cpu))
            self.ram_value_label.configure(text=format_percent(ram))
            self._draw_meter("cpu", self._meter_values["cpu"])
            self._draw_meter("ram", self._meter_values["ram"])

    def _refresh_all(self) -> None:
        try:
            status = self.api.get_runtime_status()
        except Exception:
            return
        self._cached_status = status
        self._refresh_messages(status)
        self._refresh_log(status)
        self._apply_runtime_status(status)

    def _apply_runtime_status(self, status: dict[str, Any]) -> None:
        if status.get("shutdown_requested"):
            self.shutdown()
            return
        if not self._workspace_open:
            return
        self.mode_var.set(str(status.get("mode", "auto")).upper())
        uptime = format_uptime(status.get("uptime_seconds", 0))
        self.uptime_label.configure(text=f"UPTIME  {uptime}")
        latency = "--" if self._last_latency_ms is None else f"{self._last_latency_ms:.0f} ms"
        self.latency_label.configure(text=f"LATENCY  {latency}")
        activities = status.get("recent_activity", [])
        alerts = sum(1 for item in activities if item.get("level") == "error")
        self.alerts_label.configure(text=f"ALERTS  {alerts}")
        self._last_route = str(status.get("last_route", "AWAITING")).upper()
        if status.get("voice_enabled"):
            self._voice_enabled = True
            self.voice_button.configure(text="MIC ON", fg=GREEN)
        else:
            self._voice_enabled = False
            self.voice_button.configure(text="MIC OFF", fg=CYAN)
        self.footer_status.configure(text=f"{self._last_route} ROUTING")
        voice_state = str(status.get("voice_state", "off"))
        if voice_state == "processing":
            self.set_state("thinking")
        elif voice_state == "speaking":
            self.set_state("responding")
        elif voice_state == "error":
            self.set_state("alert")
        elif voice_state in ("listening", "preparing"):
            self.set_state("idle")
            self.state_title.configure(text="LISTENING  ·  VOICE READY", fg=CYAN)
        elif not self._busy and time.monotonic() - self._last_manual_state > 8:
            if self.state not in ("alert",):
                self.set_state("idle")

    def _poll_runtime(self) -> None:
        if self._closing:
            return
        try:
            self._refresh_all()
            now = time.monotonic()
            if self._workspace_open and now - self._last_health_poll >= 2.0:
                self._last_health_poll = now
                self._refresh_health()
        except (tk.TclError, RuntimeError):
            pass
        self.root.after(850, self._poll_runtime)

    def _on_mode_selected(self, _event=None) -> None:
        selected = self.mode_var.get().casefold()
        try:
            result = self.api.set_mode(selected)
            if result.get("kind") == "error":
                self.footer_status.configure(text=result.get("text", "MODE ERROR"))
            else:
                self.footer_status.configure(text=f"{selected.upper()} MODE SELECTED")
                self._refresh_all()
        except Exception as error:
            self.footer_status.configure(text=f"MODE ERROR: {type(error).__name__}")

    def _run_worker(self, function, on_done) -> None:
        def worker():
            try:
                result = function()
            except Exception as error:
                result = {"kind": "error", "text": f"{type(error).__name__}: {error}"}
            try:
                self.root.after(0, lambda: on_done(result))
            except tk.TclError:
                pass
        threading.Thread(target=worker, name="ALFRED-UI-Worker", daemon=True).start()

    def send_message(self) -> None:
        if self._busy or not hasattr(self, "input_var"):
            return
        message = self.input_var.get().strip()
        if not message:
            return
        self.input_var.set("")
        self._busy = True
        self._request_started_at = time.perf_counter()
        self.set_state("thinking")
        self.footer_status.configure(text="PROCESSING REQUEST")
        self._run_worker(
            lambda: self.api.send_message(message),
            self._message_complete,
        )

    def _message_complete(self, result: dict[str, Any]) -> None:
        started = getattr(self, "_request_started_at", None)
        if started is not None:
            self._last_latency_ms = (time.perf_counter() - started) * 1000
        self._busy = False
        if result.get("kind") == "exit":
            self.shutdown()
            return
        if result.get("kind") == "error":
            self.set_state("alert")
        else:
            self.set_state("responding")
            if result.get("route"):
                self._last_route = str(result["route"]).upper()
        self._refresh_all()
        if self._workspace_open:
            self.root.after(2600, self._return_to_idle)

    def _return_to_idle(self) -> None:
        if not self._busy and self.state == "responding":
            voice_state = self._cached_status.get("voice_state", "off")
            if voice_state not in ("speaking", "processing"):
                self.set_state("idle")

    def toggle_voice(self) -> None:
        if not self._workspace_open:
            return
        self.voice_button.configure(state="disabled")
        self.footer_status.configure(text="VOICE CONTROL")
        self._run_worker(self.api.toggle_voice, self._voice_complete)

    def _voice_complete(self, result: dict[str, Any]) -> None:
        if hasattr(self, "voice_button"):
            self.voice_button.configure(state="normal")
        if result.get("kind") == "error":
            self.set_state("alert")
            self.footer_status.configure(text=str(result.get("text", "VOICE ERROR")))
        else:
            self._refresh_all()
            self.footer_status.configure(text=str(result.get("text", "VOICE UPDATED")).upper())


def launch() -> None:
    """Launch ALFRED in its compact floating-orb state."""
    root = tk.Tk()
    AlfredOrbWorkspace(root)
    root.mainloop()
