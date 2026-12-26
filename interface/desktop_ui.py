"""Native Tkinter desktop interface for ALFRED.

The interface uses only Python's standard library. Long-running AI and
computer-inspection work runs in a worker thread so the window stays responsive.
"""

from __future__ import annotations

import queue
import re
import threading
import time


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
        average_confidence = ocr.get("average_confidence")
        if isinstance(average_confidence, (int, float)):
            sections.append(
                f"Average OCR confidence: {average_confidence:.0f}% "
                "(estimates can be wrong)."
            )
        visible_lines = ocr.get("lines", [])
        if visible_lines:
            sections.extend(["", "TEXT READ FROM THE SCREEN"])
            for line in visible_lines[:16]:
                position = ""
                if isinstance(line.get("left"), int) and isinstance(line.get("top"), int):
                    position = f"({line['left']}, {line['top']}) "
                confidence = line.get("confidence")
                confidence_label = (
                    f" [{confidence:.0f}%]" if isinstance(confidence, (int, float))
                    else ""
                )
                sections.append(f"{position}{line.get('text', '')}{confidence_label}")
            if ocr.get("truncated") or len(visible_lines) > 16:
                sections.append("More recognised lines were omitted from this summary.")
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

    from computer.screen_context import summarize_screen_context
    context = summarize_screen_context(report)
    if context["window_title"]:
        sections.extend(["", "INTERFACE CONTEXT"])
        controls = context["named_enabled_controls"]
        if controls:
            sections.append("Named enabled controls (not verified clickable):")
            for control in controls:
                sections.append(f"- {control['control_type']}: {control['name']}")
            if context["controls_truncated"]:
                sections.append("The control list is incomplete.")
        else:
            sections.append("No named enabled action controls were reported.")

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

    # HUD palette, in the spirit of a Stark Industries interface: near-black
    # glass panels, a cyan "arc reactor" accent, and amber for the user's own
    # lines in the transcript (so YOU/ALFRED read like two distinct channels
    # in a comms log).
    BACKGROUND = "#05090d"
    SIDEBAR = "#070d14"
    PANEL = "#09131c"
    PANEL_LIGHT = "#102030"
    TEXT = "#d8f6ff"
    MUTED = "#5f8898"
    ACCENT = "#3fe4ff"
    ACCENT_DARK = "#0f2d3a"
    BORDER = "#12384a"
    AMBER = "#ffb454"
    DANGER = "#ff6b6b"
    MONO = "Consolas"

    def __init__(self, root):
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.mode = tk.StringVar(value="auto")
        self.status = tk.StringVar(value="READY · LOCAL + CLOUD ROUTING")
        self.clock_var = tk.StringVar(value="")
        self.messages = queue.Queue()
        self.busy = False
        self.zoom_level = 1.0
        self._zoom_fonts = {}
        self._zoom_base_sizes = {}
        self._zoom_original_widget_fonts = {}
        self._zoom_original_tag_fonts = {}

        root.title("ALFRED — Personal AI")
        root.geometry("88x88+80+120")
        root.minsize(1, 1)
        root.configure(bg=self.BACKGROUND)
        self._configure_styles()
        self._build_layout()
        self._setup_floating_orb()
        self._bind_zoom_shortcuts()
        self._append_message(
            "ALFRED",
            "Good to see you. I'm ready to help with your work, files, "
            "applications and questions. Choose an action or type a message below.",
            "assistant",
        )
        self._append_message("PRIVACY", mode_notice("auto"), "system")
        self._poll_messages()
        self._tick_clock()
        self._refresh_system_health()
        self.input.focus_set()

    def _tick_clock(self):
        """Keep the header readout showing the current time, HUD-style."""
        self.clock_var.set(time.strftime("%H:%M:%S"))
        self.root.after(1000, self._tick_clock)

    def _setup_floating_orb(self):
        """Create a small, draggable orb and its matching quick-action surface."""
        self.orb_expanded = False
        self.workspace_open = False
        self._orb_drag_start = None
        self._orb_drag_moved = False
        self._orb_canvas = self.tk.Canvas(
            self.root, width=88, height=88, bg=self.BACKGROUND,
            highlightthickness=0, bd=0,
        )
        self._orb_panel = self.tk.Frame(
            self.root, bg=self.PANEL, highlightthickness=1,
            highlightbackground=self.BORDER,
        )
        try:
            self.root.wm_attributes("-transparentcolor", self.BACKGROUND)
        except self.tk.TclError:
            pass
        self.root.wm_attributes("-topmost", True)
        self.root.overrideredirect(True)
        self.root.protocol("WM_DELETE_WINDOW", self._quit_app)
        self._draw_floating_orb()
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

    def _draw_floating_orb(self):
        """Draw a compact energy-core orb with layered glow and orbital details."""
        canvas = self._orb_canvas
        canvas.delete("all")

        # Deep outer aura and nested rings create a brighter silhouette at small size.
        canvas.create_oval(1, 1, 87, 87, fill="#081326", outline="#102b49", width=1)
        canvas.create_oval(4, 4, 84, 84, outline="#164b78", width=2)
        canvas.create_oval(8, 8, 80, 80, outline="#237db2", width=1)
        canvas.create_oval(12, 12, 76, 76, outline="#174a75", width=1)

        # Four dial ticks on the outer ring, amber to echo the transcript's
        # YOU channel and give the orb a reactor-gauge feel.
        for x1, y1, x2, y2 in (
            (44, 4, 44, 10), (78, 44, 84, 44), (44, 78, 44, 84), (4, 44, 10, 44),
        ):
            canvas.create_line(x1, y1, x2, y2, fill="#ffb454", width=2)

        # Two broken orbital paths and a fine inner orbit.
        canvas.create_arc(
            5, 5, 83, 83, start=18, extent=112, style="arc",
            outline="#a2f0ff", width=2,
        )
        canvas.create_arc(
            5, 5, 83, 83, start=198, extent=116, style="arc",
            outline="#35b8f2", width=2,
        )
        canvas.create_arc(
            15, 15, 73, 73, start=48, extent=265, style="arc",
            outline="#397eae", width=1,
        )

        # Small orbiting energy points.
        for x, y, radius, color in (
            (13, 27, 2, "#baf7ff"),
            (69, 15, 2, "#62d9ff"),
            (76, 58, 2, "#d7fbff"),
            (22, 74, 1, "#49bdf0"),
        ):
            canvas.create_oval(
                x - radius, y - radius, x + radius, y + radius,
                fill=color, outline="",
            )

        # Layered glass shell and luminous core.
        canvas.create_oval(19, 19, 69, 69, fill="#091a30", outline="#4bcfff", width=2)
        canvas.create_oval(24, 24, 64, 64, fill="#0d3153", outline="#267fb4", width=1)
        canvas.create_oval(29, 29, 59, 59, fill="#145486", outline="#4ccfff", width=1)
        canvas.create_oval(33, 33, 55, 55, fill="#3ba9dc", outline="#a5f1ff", width=1)
        canvas.create_oval(37, 37, 51, 51, fill="#c9f8ff", outline="#efffff", width=1)
        canvas.create_oval(40, 40, 48, 48, fill="#ffffff", outline="")

        # A pair of highlights gives the centre a glass-like, energized finish.
        canvas.create_oval(29, 27, 36, 34, fill="#dffbff", outline="")
        canvas.create_arc(
            25, 25, 63, 63, start=205, extent=85, style="arc",
            outline="#8ceaff", width=2,
        )

    def _build_orb_panel(self):
        """Build a polished quick-launch panel that visually belongs to the orb."""
        tk = self.tk
        self._orb_panel.configure(bg=self.BACKGROUND)

        top = tk.Frame(self._orb_panel, bg=self.PANEL)
        top.place(x=1, y=1, width=378, height=118)
        tk.Label(
            top, text="ALFRED", bg=self.PANEL, fg=self.TEXT,
            font=("Segoe UI Semibold", 18, "bold"),
        ).place(x=104, y=25)
        tk.Label(
            top, text="YOUR PERSONAL AI", bg=self.PANEL, fg=self.MUTED,
            font=(self.MONO, 8, "bold"),
        ).place(x=106, y=53)
        tk.Label(
            top, text="●  READY", bg=self.PANEL, fg=self.ACCENT,
            font=(self.MONO, 8, "bold"),
        ).place(x=106, y=78)
        tk.Button(
            top, text="×", command=self._collapse_to_orb,
            bg=self.PANEL_LIGHT, fg=self.TEXT, activebackground=self.ACCENT_DARK,
            activeforeground=self.TEXT, relief="flat", bd=0,
            font=("Segoe UI", 15), cursor="hand2",
        ).place(x=336, y=17, width=28, height=28)

        tk.Label(
            self._orb_panel, text="WHAT WOULD YOU LIKE TO DO?",
            bg=self.BACKGROUND, fg=self.MUTED,
            font=(self.MONO, 8, "bold"),
        ).place(x=24, y=137)

        actions = (
            ("Type a message", "CHAT WITH ALFRED", lambda: self._open_full_workspace("type")),
            ("Understand screen", "INSPECT YOUR DESKTOP", lambda: self._open_full_workspace("desktop")),
            ("Find a file", "SEARCH YOUR FILES", lambda: self._open_full_workspace("files")),
            ("Settings", "AI MODE & PREFERENCES", lambda: self._open_full_workspace("settings")),
        )
        positions = ((22, 166), (202, 166), (22, 268), (202, 268))
        for (label, detail, command), (x, y) in zip(actions, positions):
            card = tk.Frame(
                self._orb_panel, bg=self.PANEL, highlightthickness=1,
                highlightbackground=self.BORDER,
            )
            card.place(x=x, y=y, width=156, height=88)
            tk.Button(
                card, text=label, command=command, anchor="w",
                bg=self.PANEL, fg=self.TEXT, activebackground=self.PANEL_LIGHT,
                activeforeground=self.ACCENT, relief="flat", bd=0,
                font=("Segoe UI Semibold", 10), padx=12, pady=8,
                cursor="hand2",
            ).pack(fill="x", padx=2, pady=(7, 0))
            tk.Label(
                card, text=detail, bg=self.PANEL, fg=self.MUTED,
                font=(self.MONO, 7, "bold"), anchor="w",
            ).pack(fill="x", padx=14, pady=(0, 4))

        tk.Button(
            self._orb_panel,
            text="Exit ALFRED  ·  Close the assistant",
            command=self._quit_app,
            anchor="w",
            bg=self.PANEL,
            fg=self.DANGER,
            activebackground=self.PANEL_LIGHT,
            activeforeground=self.TEXT,
            relief="flat",
            bd=0,
            font=("Segoe UI Semibold", 9, "bold"),
            padx=14,
            cursor="hand2",
        ).place(x=22, y=370, width=336, height=42)

        tk.Label(
            self._orb_panel,
            text="LOCAL-FIRST  ·  RIGHT-CLICK THE ORB FOR OPTIONS",
            bg=self.BACKGROUND, fg=self.MUTED,
            font=(self.MONO, 7, "bold"),
        ).place(x=24, y=430)

        self._panel_drag_start = None
        for widget in (top, *top.winfo_children()):
            widget.bind("<ButtonPress-1>", self._panel_press)
            widget.bind("<B1-Motion>", self._panel_drag)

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
            min(1100, max(1, self.root.winfo_screenwidth() - 24)),
            min(680, max(1, self.root.winfo_screenheight() - 48)),
        )
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        # Sized for a 1920x1080 display with room to spare on smaller ones;
        # _set_window_geometry below still clamps to whatever screen is real.
        width = min(1600, max(1, screen_width - 48))
        height = min(900, max(1, screen_height - 72))
        self._set_window_geometry(width, height)
        self.root.lift()
        self.root.focus_force()
        if action == "desktop":
            self.root.after(200, self._screen_action)
        elif action == "files":
            self.root.after(200, self._find_file_action)
        elif action == "settings":
            self.root.after(200, self.mode_picker.focus_set)
        else:
            self.root.after(200, self.input.focus_set)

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

    def _configure_styles(self):
        style = self.ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except self.tk.TclError:
            pass
        style.configure(
            "Alfred.TCombobox",
            fieldbackground=self.PANEL_LIGHT,
            background=self.PANEL_LIGHT,
            foreground=self.TEXT,
            arrowcolor=self.ACCENT,
            bordercolor=self.BORDER,
            lightcolor=self.BORDER,
            darkcolor=self.BORDER,
            padding=7,
        )
        style.map(
            "Alfred.TCombobox",
            fieldbackground=[("readonly", self.PANEL_LIGHT)],
            foreground=[("readonly", self.TEXT)],
        )

    def _build_layout(self):
        """Build ALFRED's dark, minimal assistant workspace."""
        tk = self.tk
        self.root.grid_columnconfigure(1, weight=1)
        self.root.grid_rowconfigure(0, weight=1)

        # Narrow navigation rail.
        sidebar = tk.Frame(self.root, bg=self.SIDEBAR, width=214)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.grid_columnconfigure(0, weight=1)

        brand = tk.Frame(sidebar, bg=self.SIDEBAR)
        brand.grid(row=0, column=0, sticky="ew", padx=20, pady=(24, 30))
        brand_mark = tk.Canvas(
            brand, width=42, height=42, bg=self.SIDEBAR,
            highlightthickness=0,
        )
        brand_mark.pack(side="left", padx=(0, 10))
        brand_mark.create_oval(2, 2, 40, 40, outline=self.ACCENT_DARK, width=2)
        brand_mark.create_arc(
            1, 1, 41, 41, start=35, extent=120, style="arc",
            outline=self.ACCENT, width=2,
        )
        brand_mark.create_oval(8, 8, 34, 34, fill=self.ACCENT_DARK, outline=self.ACCENT, width=1)
        brand_mark.create_text(21, 21, text="A", fill=self.TEXT, font=(self.MONO, 15, "bold"))
        brand_text = tk.Frame(brand, bg=self.SIDEBAR)
        brand_text.pack(side="left")
        tk.Label(
            brand_text, text="ALFRED", bg=self.SIDEBAR, fg=self.TEXT,
            font=("Segoe UI Semibold", 16, "bold"),
        ).pack(anchor="w")
        tk.Label(
            brand_text, text="PERSONAL AI", bg=self.SIDEBAR, fg=self.MUTED,
            font=("Segoe UI", 7, "bold"),
        ).pack(anchor="w", pady=(2, 0))

        tk.Label(
            sidebar, text="WORKSPACE", bg=self.SIDEBAR, fg=self.MUTED,
            font=(self.MONO, 8, "bold"),
        ).grid(row=1, column=0, sticky="w", padx=22, pady=(0, 10))
        self._sidebar_button(sidebar, "＋   New chat", self._new_chat, 2, primary=True)
        self._sidebar_button(sidebar, "▣   Understand screen", self._screen_action, 3)
        self._sidebar_button(sidebar, "▤   Saved memories", self._memory_action, 4)

        tk.Label(
            sidebar, text="TOOLS", bg=self.SIDEBAR, fg=self.MUTED,
            font=(self.MONO, 8, "bold"),
        ).grid(row=5, column=0, sticky="w", padx=22, pady=(24, 10))
        self._sidebar_button(sidebar, "↗   Open application", self._open_app_action, 6)
        self._sidebar_button(sidebar, "⌕   Find a file", self._find_file_action, 7)
        self._sidebar_button(sidebar, "▦   Installed apps", self._list_apps_action, 8)

        self._build_system_health_panel(sidebar, 9)

        sidebar_bottom = tk.Frame(sidebar, bg=self.SIDEBAR)
        sidebar_bottom.grid(row=12, column=0, sticky="sew", padx=18, pady=18)
        tk.Frame(sidebar_bottom, bg=self.BORDER, height=1).pack(fill="x", pady=(0, 12))
        tk.Label(
            sidebar_bottom, text="●  PRIVATE BY DEFAULT", bg=self.SIDEBAR,
            fg=self.ACCENT, font=(self.MONO, 8, "bold"),
        ).pack(anchor="w")
        tk.Label(
            sidebar_bottom, text="Screen inspection stays on this device.",
            bg=self.SIDEBAR, fg=self.MUTED, font=("Segoe UI", 8),
            wraplength=175, justify="left",
        ).pack(anchor="w", pady=(6, 0))

        # Main assistant area.
        main = tk.Frame(self.root, bg=self.BACKGROUND)
        main.grid(row=0, column=1, sticky="nsew", padx=24, pady=20)
        main.grid_columnconfigure(0, weight=1)
        main.grid_columnconfigure(1, weight=0)
        main.grid_rowconfigure(1, weight=1)

        header = tk.Frame(main, bg=self.BACKGROUND)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 18))
        header.grid_columnconfigure(0, weight=1)

        heading = tk.Frame(header, bg=self.BACKGROUND)
        heading.grid(row=0, column=0, sticky="w")
        tk.Label(
            heading, text="// ALFRED CORE", bg=self.BACKGROUND,
            fg=self.ACCENT, font=(self.MONO, 9, "bold"),
        ).pack(anchor="w")
        tk.Label(
            heading, text="How can I help?", bg=self.BACKGROUND,
            fg=self.TEXT, font=("Segoe UI Semibold", 22, "bold"),
        ).pack(anchor="w", pady=(3, 0))
        tk.Label(
            heading, text="Your work, your files, your digital world.",
            bg=self.BACKGROUND, fg=self.MUTED, font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(3, 0))

        header_actions = tk.Frame(header, bg=self.BACKGROUND)
        header_actions.grid(row=0, column=1, sticky="e")
        clock_box = tk.Frame(header_actions, bg=self.BACKGROUND)
        clock_box.pack(side="left", padx=(0, 14))
        tk.Label(
            clock_box, textvariable=self.clock_var, bg=self.BACKGROUND,
            fg=self.ACCENT, font=(self.MONO, 15, "bold"),
        ).pack(anchor="e")
        tk.Label(
            clock_box, text="AUTO ROUTING", bg=self.BACKGROUND, fg=self.MUTED,
            font=(self.MONO, 7, "bold"),
        ).pack(anchor="e")
        mode_card = tk.Frame(
            header_actions, bg=self.PANEL, highlightthickness=2,
            highlightbackground=self.BORDER, padx=10, pady=7,
        )
        mode_card.pack(side="left", padx=(0, 8))
        tk.Label(
            mode_card, text="AI MODE", bg=self.PANEL, fg=self.MUTED,
            font=(self.MONO, 7, "bold"),
        ).pack(side="left", padx=(0, 8))
        self.mode_picker = self.ttk.Combobox(
            mode_card, textvariable=self.mode, values=("auto", "local", "cloud"),
            state="readonly", width=8, style="Alfred.TCombobox",
        )
        self.mode_picker.pack(side="left")
        self.mode_picker.bind("<<ComboboxSelected>>", self._mode_changed)
        tk.Button(
            header_actions, text="◉ MINIMIZE TO ORB",
            command=self._collapse_to_orb,
            bg=self.PANEL, fg=self.ACCENT, activebackground=self.PANEL_LIGHT,
            activeforeground=self.TEXT, relief="flat", bd=0,
            font=(self.MONO, 8, "bold"), padx=12, pady=10, cursor="hand2",
        ).pack(side="left")

        chat_panel = tk.Frame(
            main, bg=self.PANEL, highlightthickness=2,
            highlightbackground=self.BORDER,
        )
        chat_panel.grid(row=1, column=0, sticky="nsew")
        chat_panel.grid_columnconfigure(0, weight=1)
        chat_panel.grid_rowconfigure(1, weight=1)

        self._build_core_orb(chat_panel)

        transcript_frame = tk.Frame(chat_panel, bg=self.PANEL)
        transcript_frame.grid(row=1, column=0, sticky="nsew", padx=22, pady=(10, 10))
        transcript_frame.grid_columnconfigure(0, weight=1)
        transcript_frame.grid_rowconfigure(0, weight=1)
        self.transcript = tk.Text(
            transcript_frame, wrap="word", state="disabled",
            bg=self.PANEL, fg=self.TEXT, insertbackground=self.TEXT,
            relief="flat", borderwidth=0, padx=12, pady=12,
            font=("Segoe UI", 10), spacing1=5, spacing3=10,
            selectbackground="#24517a",
        )
        self.transcript.grid(row=0, column=0, sticky="nsew")
        scrollbar = tk.Scrollbar(
            transcript_frame, command=self.transcript.yview,
            bg=self.PANEL, troughcolor=self.PANEL, relief="flat",
            activebackground=self.ACCENT,
        )
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.transcript.configure(yscrollcommand=scrollbar.set)
        self.transcript.tag_configure(
            "assistant_name", foreground=self.ACCENT,
            font=(self.MONO, 10, "bold"), spacing1=14, spacing3=5,
        )
        self.transcript.tag_configure(
            "user_name", foreground=self.AMBER,
            font=(self.MONO, 10, "bold"), spacing1=14, spacing3=5,
        )
        self.transcript.tag_configure(
            "assistant_body", foreground=self.TEXT,
            font=("Segoe UI", 10), lmargin1=3, lmargin2=3, spacing3=10,
        )
        self.transcript.tag_configure(
            "user_body", foreground="#ffe8cf",
            font=("Segoe UI", 10), lmargin1=3, lmargin2=3, spacing3=10,
        )
        self.transcript.tag_configure(
            "system_body", foreground=self.MUTED,
            font=("Segoe UI", 9, "italic"), lmargin1=3, lmargin2=3, spacing3=9,
        )
        self.transcript.tag_configure(
            "heading1", foreground=self.ACCENT,
            font=("Segoe UI Semibold", 13, "bold"), spacing1=10, spacing3=5,
        )
        self.transcript.tag_configure(
            "heading2", foreground=self.TEXT,
            font=("Segoe UI Semibold", 11, "bold"), spacing1=8, spacing3=4,
        )
        self.transcript.tag_configure(
            "inline_bold", font=("Segoe UI Semibold", 10, "bold"),
        )
        self.transcript.tag_configure(
            "inline_italic", font=("Segoe UI", 10, "italic"),
        )
        self.transcript.tag_configure(
            "inline_code", foreground="#b9edff", background=self.PANEL_LIGHT,
            font=("Consolas", 9),
        )
        self.transcript.tag_configure(
            "code_block", foreground="#c8e7ff", background="#091321",
            font=("Consolas", 9), lmargin1=12, lmargin2=12,
            rmargin=10, spacing1=3, spacing3=5,
        )
        self.transcript.tag_configure(
            "list_marker", foreground=self.ACCENT,
            font=("Segoe UI Semibold", 10, "bold"),
        )
        self.transcript.tag_configure("separator", foreground=self.BORDER)

        self._build_right_column(main)

        composer_shell = tk.Frame(
            main, bg=self.PANEL, highlightthickness=2,
            highlightbackground=self.BORDER,
        )
        composer_shell.grid(row=2, column=0, sticky="ew", pady=(14, 0))
        composer_shell.grid_columnconfigure(0, weight=1)
        composer_top = tk.Frame(composer_shell, bg=self.PANEL)
        composer_top.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 0))
        tk.Label(
            composer_top, text="MESSAGE ALFRED", bg=self.PANEL,
            fg=self.MUTED, font=(self.MONO, 7, "bold"),
        ).pack(side="left")
        tk.Label(
            composer_top, text="ENTER TO SEND", bg=self.PANEL,
            fg=self.MUTED, font=(self.MONO, 7, "bold"),
        ).pack(side="right")

        composer = tk.Frame(composer_shell, bg=self.PANEL)
        composer.grid(row=1, column=0, sticky="ew", padx=12, pady=(6, 12))
        composer.grid_columnconfigure(1, weight=1)
        tk.Label(
            composer, text=">>", bg=self.PANEL, fg=self.ACCENT,
            font=(self.MONO, 14, "bold"),
        ).grid(row=0, column=0, padx=(2, 8))
        self.input = tk.Entry(
            composer, bg=self.PANEL_LIGHT, fg=self.TEXT,
            insertbackground=self.TEXT, relief="flat", bd=0,
            font=("Segoe UI", 11), highlightthickness=1,
            highlightbackground=self.BORDER, highlightcolor=self.ACCENT,
        )
        self.input.grid(row=0, column=1, sticky="ew", ipady=13, padx=(0, 10))
        self.input.bind("<Return>", self._send_message)
        self.send_button = tk.Button(
            composer, text="SEND ▸", command=self._send_message,
            bg=self.ACCENT, fg="#041523", activebackground="#9beaff",
            activeforeground="#041523", relief="flat", bd=0,
            font=(self.MONO, 10, "bold"), padx=20, pady=12,
            cursor="hand2",
        )
        self.send_button.grid(row=0, column=2)

        status_bar = tk.Frame(main, bg=self.BACKGROUND)
        status_bar.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        tk.Label(
            status_bar, textvariable=self.status, bg=self.BACKGROUND,
            fg=self.MUTED, font=(self.MONO, 8, "bold"),
        ).pack(side="left")
        tk.Label(
            status_bar, text="ALFRED  ·  DHARANI DHARAN K.S.",
            bg=self.BACKGROUND, fg=self.MUTED, font=(self.MONO, 8),
        ).pack(side="right")

    def _section_label(self, parent, text, row):
        self.tk.Label(
            parent, text=text, bg=self.SIDEBAR, fg=self.MUTED,
            font=(self.MONO, 8, "bold"),
        ).grid(row=row, column=0, sticky="w", padx=22, pady=(10, 8))

    # ---- Inline reactive core orb (main workspace, not the floating orb) ----

    _CORE_STATE_LABELS = {
        "idle": "READY",
        "thinking": "THINKING",
        "responding": "ALFRED",
        "alert": "ATTENTION",
    }

    def _build_core_orb(self, parent):
        """Place the big status orb above the transcript in the main workspace.

        This is a separate widget from the small floating/minimized orb -
        it's a status indicator for the conversation, always visible while
        the workspace is open, and it changes shape with what ALFRED is
        doing (idle / thinking / responding / needs attention).
        """
        tk = self.tk
        wrap = tk.Frame(parent, bg=self.PANEL)
        wrap.grid(row=0, column=0, pady=(18, 2))
        self._core_canvas = tk.Canvas(
            wrap, width=150, height=150, bg=self.PANEL, highlightthickness=0,
        )
        self._core_canvas.pack()
        self._core_state = "idle"
        self._draw_core_orb("idle")

    def _set_core_state(self, state):
        """Switch the core orb's drawing to reflect what ALFRED is doing."""
        self._core_state = state
        if hasattr(self, "_core_canvas"):
            self._draw_core_orb(state)

    def _draw_core_orb(self, state):
        canvas = self._core_canvas
        canvas.delete("all")
        size = 150
        cx = cy = size // 2
        alert = state == "alert"
        accent = self.DANGER if alert else self.ACCENT
        dim = "#5a2a20" if alert else self.ACCENT_DARK

        canvas.create_oval(4, 4, size - 4, size - 4, outline=self.BORDER, width=1)

        if state == "thinking":
            canvas.create_oval(cx - 58, cy - 24, cx + 58, cy + 24, outline=accent, width=2)
            canvas.create_oval(cx - 24, cy - 58, cx + 24, cy + 58, outline=dim, width=1)
            core_radius = 24
        elif state == "responding":
            canvas.create_oval(cx - 64, cy - 64, cx + 64, cy + 64, outline=accent, width=3)
            canvas.create_oval(cx - 48, cy - 48, cx + 48, cy + 48, outline=dim, width=1)
            core_radius = 36
        else:
            canvas.create_oval(cx - 56, cy - 56, cx + 56, cy + 56, outline=dim, width=1)
            core_radius = 30

        canvas.create_oval(
            cx - core_radius, cy - core_radius, cx + core_radius, cy + core_radius,
            fill=dim, outline="",
        )
        inner_radius = max(6, core_radius - 10)
        canvas.create_oval(
            cx - inner_radius, cy - inner_radius, cx + inner_radius, cy + inner_radius,
            fill=accent, outline="",
        )
        canvas.create_oval(cx - 6, cy - 6, cx + 6, cy + 6, fill="#ffffff", outline="")
        canvas.create_text(
            cx, size - 6, text=self._CORE_STATE_LABELS.get(state, "READY"),
            fill=accent if alert else self.MUTED, font=(self.MONO, 8, "bold"),
        )

    # ---- Right-hand activity column (decorative placeholders) ----

    def _build_right_column(self, main):
        tk = self.tk
        right_column = tk.Frame(main, bg=self.BACKGROUND, width=240)
        right_column.grid(row=0, column=1, rowspan=3, sticky="ns", padx=(18, 0))
        right_column.grid_propagate(False)

        self._build_stat_card(right_column, "SESSION ACTIVITY", "433", "▲ actions today")
        self._build_stat_card(right_column, "FILES INDEXED", "1,284", "across 6 folders")

        today_card = tk.Frame(
            right_column, bg=self.PANEL, highlightthickness=1,
            highlightbackground=self.BORDER,
        )
        today_card.pack(fill="both", expand=True, pady=(0, 0))
        tk.Label(
            today_card, text="TODAY", bg=self.PANEL, fg=self.MUTED,
            font=(self.MONO, 9, "bold"),
        ).pack(anchor="w", padx=14, pady=(12, 8))
        for line in (
            "09:40  Screen inspected",
            "09:41  File search · resume",
            "09:44  Opened VS Code",
            "09:52  Memory saved · 1",
            "10:08  Mode switched · auto",
        ):
            tk.Label(
                today_card, text=line, bg=self.PANEL, fg=self.TEXT,
                font=(self.MONO, 9), anchor="w",
            ).pack(anchor="w", padx=14, pady=2)

    def _build_stat_card(self, parent, title, value, sub):
        card = self.tk.Frame(
            parent, bg=self.PANEL, highlightthickness=1,
            highlightbackground=self.BORDER,
        )
        card.pack(fill="x", pady=(0, 14))
        self.tk.Label(
            card, text=title, bg=self.PANEL, fg=self.MUTED,
            font=(self.MONO, 9, "bold"),
        ).pack(anchor="w", padx=14, pady=(12, 2))
        self.tk.Label(
            card, text=value, bg=self.PANEL, fg=self.TEXT,
            font=("Segoe UI Semibold", 20, "bold"),
        ).pack(anchor="w", padx=14)
        self.tk.Label(
            card, text=sub, bg=self.PANEL, fg=self.ACCENT,
            font=(self.MONO, 8), anchor="w",
        ).pack(anchor="w", padx=14, pady=(2, 12))

    # ---- Real system health (CPU / memory / disk via psutil) ----

    def _build_system_health_panel(self, sidebar, row):
        tk = self.tk
        tk.Label(
            sidebar, text="SYSTEM HEALTH", bg=self.SIDEBAR, fg=self.MUTED,
            font=(self.MONO, 8, "bold"),
        ).grid(row=row, column=0, sticky="w", padx=22, pady=(24, 10))

        gauges = tk.Frame(sidebar, bg=self.SIDEBAR)
        gauges.grid(row=row + 1, column=0, sticky="w", padx=16)
        self._health_canvases = {}
        for key, title in (("cpu_percent", "CPU"), ("memory_percent", "RAM"), ("disk_percent", "DISK")):
            cell = tk.Frame(gauges, bg=self.SIDEBAR)
            cell.pack(side="left", padx=4)
            canvas = tk.Canvas(
                cell, width=52, height=52, bg=self.SIDEBAR, highlightthickness=0,
            )
            canvas.pack()
            self._health_canvases[key] = canvas
            tk.Label(
                cell, text=title, bg=self.SIDEBAR, fg=self.MUTED,
                font=(self.MONO, 7, "bold"),
            ).pack(pady=(4, 0))
            self._draw_ring_gauge(canvas, 0.0, self.ACCENT_DARK)

        self._health_status = tk.Label(
            sidebar, text="reading system health…", bg=self.SIDEBAR,
            fg=self.MUTED, font=(self.MONO, 7), wraplength=180, justify="left",
        )
        self._health_status.grid(row=row + 2, column=0, sticky="w", padx=22, pady=(10, 0))

    def _draw_ring_gauge(self, canvas, percent, color):
        canvas.delete("all")
        size = 52
        pad = 4
        canvas.create_oval(pad, pad, size - pad, size - pad, outline=self.BORDER, width=3)
        extent = -max(0.0, min(100.0, percent)) / 100 * 360
        if extent:
            canvas.create_arc(
                pad, pad, size - pad, size - pad, start=90, extent=extent,
                style="arc", outline=color, width=3,
            )
        canvas.create_text(
            size // 2, size // 2, text=str(int(round(percent))),
            fill=self.TEXT, font=(self.MONO, 10, "bold"),
        )

    def _refresh_system_health(self):
        """Poll real CPU/memory/disk usage and redraw the sidebar gauges."""
        from computer.system_stats import SystemStatsError, get_system_stats

        if hasattr(self, "_health_canvases"):
            try:
                stats = get_system_stats()
            except SystemStatsError as error:
                self._health_status.configure(text=str(error))
            else:
                self._health_status.configure(text="live · updates every 2s")
                for key, canvas in self._health_canvases.items():
                    value = stats[key]
                    color = self.DANGER if value >= 90 else self.ACCENT
                    self._draw_ring_gauge(canvas, value, color)
        self.root.after(2000, self._refresh_system_health)

    def _sidebar_button(self, parent, text, command, row, primary=False):
        bg = self.ACCENT_DARK if primary else self.SIDEBAR
        fg = self.ACCENT if primary else "#c3cee0"
        button = self.tk.Button(
            parent, text=text, command=command, anchor="w",
            bg=bg, fg=fg, activebackground=self.PANEL_LIGHT,
            activeforeground=self.TEXT, relief="flat", bd=0,
            font=(self.MONO, 9, "bold" if primary else "normal"),
            padx=13, pady=11, cursor="hand2",
        )
        button.grid(row=row, column=0, sticky="ew", padx=13, pady=2)
        return button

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

    def _append_message(self, sender, message, kind="assistant"):
        self.transcript.configure(state="normal")
        name_tag = "user_name" if kind == "user" else "assistant_name"
        body_tag = "user_body" if kind == "user" else (
            "system_body" if kind == "system" else "assistant_body"
        )
        self.transcript.insert("end", f"{sender}\n", name_tag)
        self._insert_formatted_body(message, (body_tag,))
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    def _set_busy(self, busy):
        self.busy = busy
        self.send_button.configure(state="disabled" if busy else "normal")
        self.status.set("WORKING · PLEASE WAIT" if busy else "READY · LOCAL + CLOUD ROUTING")
        if busy:
            self._set_core_state("thinking")

    def _send_message(self, _event=None):
        if self.busy:
            return "break"
        message = self.input.get().strip()
        if not message:
            return "break"
        self.input.delete(0, "end")
        self._append_message("YOU", message, "user")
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
                from ai_engine.ai_router import ask_ai
                response = ask_ai(message, model=mode)
            self.messages.put(("response", str(response)))
        except Exception as error:
            self.messages.put(("error", f"{type(error).__name__}: {error}"))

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
        if lowered == "understand screen":
            from computer.screen_understanding import understand_screen
            return format_screen_report(understand_screen())
        if lowered == "read screen":
            from computer.screen_vision import read_screen_layout
            layout = read_screen_layout()
            if not layout["lines"]:
                return "I couldn't detect readable text on the screen."
            return "\n".join(
                f"({line['left']}, {line['top']}) "
                f"[{line.get('confidence', 0):.0f}%] {line['text']}"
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
            from computer.app_discovery import open_discovered_application
            # lowered is already casefold()+strip()'d, so reaching this branch
            # guarantees message has a real second token; this length check is
            # defensive only, kept so a future caller of _handle_command that
            # skips that normalization (tests, a new entry point) can't hit an
            # unpack crash here the way main.py once guarded against.
            parts = message.split(maxsplit=1)
            app_name = parts[1].strip() if len(parts) == 2 else ""
            if not app_name:
                return "Please provide an application name, e.g. 'open notepad'."
            return open_discovered_application(app_name)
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

    def _poll_messages(self):
        try:
            while True:
                kind, message = self.messages.get_nowait()
                if kind == "mode":
                    self.mode.set(message)
                    self.status.set(f"AI MODE · {message.upper()}")
                    self._append_message("PRIVACY", mode_notice(message), "system")
                    continue
                self._append_message(
                    "ALFRED" if kind == "response" else "SYSTEM",
                    message,
                    "assistant" if kind == "response" else "system",
                )
                self._set_busy(False)
                if kind == "error":
                    self._set_core_state("alert")
                else:
                    self._set_core_state("responding")
                    self.root.after(2500, lambda: self._set_core_state("idle"))
        except queue.Empty:
            pass
        self.root.after(100, self._poll_messages)

    def _mode_changed(self, _event=None):
        self.status.set(f"AI MODE · {self.mode.get().upper()}")
        self._append_message("SYSTEM", f"AI mode changed to {self.mode.get().upper()}.", "system")
        self._append_message("PRIVACY", mode_notice(self.mode.get()), "system")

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
        self._append_message("YOU", "List installed Start Menu applications", "user")
        self._set_busy(True)

        def work():
            try:
                from computer.app_discovery import discover_applications
                apps = discover_applications()
                response = "\n".join(f"• {name}" for name in apps) if apps else "No Start Menu application shortcuts were found."
                self.messages.put(("response", response))
            except Exception as error:
                self.messages.put(("error", f"{type(error).__name__}: {error}"))

        threading.Thread(target=work, daemon=True).start()

    def _new_chat(self):
        if self.busy:
            return
        from ai_engine.local_ai import reset_conversation_history
        reset_conversation_history()
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        self.transcript.configure(state="disabled")
        self._append_message(
            "ALFRED",
            "New conversation started. Your saved long-term memories remain unchanged.",
            "assistant",
        )
        self.input.focus_set()


def launch():
    """Start ALFRED's desktop interface."""
    import tkinter as tk

    root = tk.Tk()
    AlfredDesktopApp(root)
    root.mainloop()


if __name__ == "__main__":
    launch()
