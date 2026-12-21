"""Native Tkinter desktop interface for ALFRED.

The interface uses only Python's standard library. Long-running AI and
computer-inspection work runs in a worker thread so the window stays responsive.
"""

from __future__ import annotations

import queue
import re
import threading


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

    BACKGROUND = "#07111f"
    SIDEBAR = "#0a192a"
    PANEL = "#10243a"
    PANEL_LIGHT = "#19354d"
    TEXT = "#f2f7ff"
    MUTED = "#8495b3"
    ACCENT = "#65e1ff"
    ACCENT_DARK = "#102f4b"
    BORDER = "#28516b"

    def __init__(self, root):
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.mode = tk.StringVar(value="auto")
        self.status = tk.StringVar(value="READY · LOCAL + CLOUD ROUTING")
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
        self.input.focus_set()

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

    def _draw_hologram(self, canvas, size, background):
        """Draw a scalable retro-OVA hologram with lightweight vectors."""
        canvas.delete("all")
        scale = size / 88

        def oval(x1, y1, x2, y2, **kw):
            return canvas.create_oval(*(v * scale for v in (x1, y1, x2, y2)), **kw)

        def arc(x1, y1, x2, y2, start, extent, color, width=1):
            canvas.create_arc(*(v * scale for v in (x1, y1, x2, y2)),
                              start=start, extent=extent, style="arc",
                              outline=color, width=max(1, width * scale))

        def line(points, color):
            canvas.create_line(*(v * scale for v in points), fill=color,
                               width=max(1, scale))

        # Dark glass lens and concentric light layers.
        oval(2, 2, 86, 86, fill="#07162b", outline="#18446c", width=1)
        oval(7, 7, 81, 81, fill="#091d36", outline="#26688c", width=1)
        oval(13, 13, 75, 75, fill="#0a2946", outline="#164a70", width=1)
        oval(20, 20, 68, 68, fill="#103c5b", outline="#287e9e", width=1)
        oval(27, 27, 61, 61, fill="#155e7e", outline="#45c3e3", width=1)
        oval(33, 33, 55, 55, fill="#2389a8", outline="#71e3f5", width=1)
        oval(38, 38, 50, 50, fill="#8beeff", outline="#c9faff", width=1)
        oval(42, 42, 46, 46, fill="#f2ffff", outline="")
        # Broken instrument rings and projected scan lines.
        arc(3, 3, 85, 85, 20, 100, "#5de4ff", 2)
        arc(3, 3, 85, 85, 200, 100, "#3bb8ec", 2)
        arc(9, 9, 79, 79, 135, 85, "#2c83b3")
        arc(9, 9, 79, 79, 315, 85, "#2c83b3")
        arc(17, 17, 71, 71, 35, 110, "#80eaff")
        arc(17, 17, 71, 71, 215, 110, "#4bc9f0")
        for y in (26, 32, 38, 50, 56, 62):
            inset = abs(44 - y) * 0.45
            line((23 + inset, y, 65 - inset, y), "#28718e")
        line((16, 44, 27, 44), "#56d6f4")
        line((61, 44, 72, 44), "#56d6f4")
        line((44, 16, 44, 25), "#56d6f4")
        line((44, 63, 44, 72), "#56d6f4")
        for x, y in ((13, 23), (72, 20), (76, 60), (20, 72)):
            oval(x-1.5, y-1.5, x+1.5, y+1.5, fill="#a7f4ff", outline="")
        arc(22, 19, 62, 59, 45, 80, "#b0f4ff", 2)

    def _draw_floating_orb(self):
        """Render the same holographic core used in the workspace."""
        self._draw_hologram(self._orb_canvas, 88, self.BACKGROUND)

    def _build_orb_panel(self):
        """Build a polished quick-launch panel that visually belongs to the orb."""
        tk = self.tk
        self._orb_panel.configure(bg=self.BACKGROUND)

        top = tk.Frame(self._orb_panel, bg=self.PANEL)
        top.place(x=1, y=1, width=378, height=118)
        tk.Frame(top, bg=self.ACCENT, height=2).place(x=0, y=0, width=378)
        tk.Label(
            top, text="ALFRED", bg=self.PANEL, fg=self.TEXT,
            font=("Segoe UI Semibold", 18, "bold"),
        ).place(x=104, y=25)
        tk.Label(
            top, text="HOLOGRAPHIC CORE", bg=self.PANEL, fg=self.MUTED,
            font=("Segoe UI", 8, "bold"),
        ).place(x=106, y=53)
        tk.Label(
            top, text="●  CORE ONLINE", bg=self.PANEL, fg=self.ACCENT,
            font=("Segoe UI", 8, "bold"),
        ).place(x=106, y=78)
        tk.Button(
            top, text="×", command=self._collapse_to_orb,
            bg=self.PANEL_LIGHT, fg=self.TEXT, activebackground=self.ACCENT_DARK,
            activeforeground=self.TEXT, relief="flat", bd=0,
            font=("Segoe UI", 15), cursor="hand2",
        ).place(x=336, y=17, width=28, height=28)

        tk.Label(
            self._orb_panel, text="01  /  QUICK COMMANDS",
            bg=self.BACKGROUND, fg=self.MUTED,
            font=("Segoe UI", 8, "bold"),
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
                font=("Segoe UI", 7, "bold"), anchor="w",
            ).pack(fill="x", padx=14, pady=(0, 4))

        tk.Button(
            self._orb_panel,
            text="Exit ALFRED  ·  Close the assistant",
            command=self._quit_app,
            anchor="w",
            bg=self.PANEL,
            fg="#ffb7c2",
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
            text="CORE LINK  /  RIGHT-CLICK FOR OPTIONS",
            bg=self.BACKGROUND, fg="#6f83a5",
            font=("Segoe UI", 7, "bold"),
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
        self._draw_hologram(brand_mark, 42, self.SIDEBAR)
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
            sidebar, text="WORKSPACE", bg=self.SIDEBAR, fg="#607796",
            font=("Segoe UI", 8, "bold"),
        ).grid(row=1, column=0, sticky="w", padx=22, pady=(0, 10))
        self._sidebar_button(sidebar, "＋   New chat", self._new_chat, 2, primary=True)
        self._sidebar_button(sidebar, "▣   Understand screen", self._screen_action, 3)
        self._sidebar_button(sidebar, "▤   Saved memories", self._memory_action, 4)

        tk.Label(
            sidebar, text="TOOLS", bg=self.SIDEBAR, fg="#607796",
            font=("Segoe UI", 8, "bold"),
        ).grid(row=5, column=0, sticky="w", padx=22, pady=(24, 10))
        self._sidebar_button(sidebar, "↗   Open application", self._open_app_action, 6)
        self._sidebar_button(sidebar, "⌕   Find a file", self._find_file_action, 7)
        self._sidebar_button(sidebar, "▦   Installed apps", self._list_apps_action, 8)

        sidebar_bottom = tk.Frame(sidebar, bg=self.SIDEBAR)
        sidebar_bottom.grid(row=9, column=0, sticky="sew", padx=18, pady=18)
        tk.Frame(sidebar_bottom, bg=self.BORDER, height=1).pack(fill="x", pady=(0, 12))
        tk.Label(
            sidebar_bottom, text="●  PRIVATE BY DEFAULT", bg=self.SIDEBAR,
            fg=self.ACCENT, font=("Segoe UI", 8, "bold"),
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
        main.grid_rowconfigure(1, weight=1)

        header = tk.Frame(main, bg=self.BACKGROUND)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 18))
        header.grid_columnconfigure(0, weight=1)

        heading = tk.Frame(header, bg=self.BACKGROUND)
        heading.grid(row=0, column=0, sticky="w")
        tk.Label(
            heading, text="ALFRED  /  COMMAND DECK", bg=self.BACKGROUND,
            fg=self.ACCENT, font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w")
        tk.Label(
            heading, text="Assistant workspace", bg=self.BACKGROUND,
            fg=self.TEXT, font=("Segoe UI Semibold", 22, "bold"),
        ).pack(anchor="w", pady=(3, 0))
        tk.Label(
            heading, text="LOCAL CORE  •  HYBRID INTELLIGENCE",
            bg=self.BACKGROUND, fg=self.MUTED, font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(3, 0))

        header_actions = tk.Frame(header, bg=self.BACKGROUND)
        header_actions.grid(row=0, column=1, sticky="e")
        mode_card = tk.Frame(
            header_actions, bg=self.PANEL, highlightthickness=1,
            highlightbackground=self.BORDER, padx=10, pady=7,
        )
        mode_card.pack(side="left", padx=(0, 8))
        tk.Label(
            mode_card, text="AI MODE", bg=self.PANEL, fg=self.MUTED,
            font=("Segoe UI", 7, "bold"),
        ).pack(side="left", padx=(0, 8))
        self.mode_picker = self.ttk.Combobox(
            mode_card, textvariable=self.mode, values=("auto", "local", "cloud"),
            state="readonly", width=8, style="Alfred.TCombobox",
        )
        self.mode_picker.pack(side="left")
        self.mode_picker.bind("<<ComboboxSelected>>", self._mode_changed)
        tk.Button(
            header_actions, text="MINIMIZE TO ORB",
            command=self._collapse_to_orb,
            bg=self.PANEL, fg=self.ACCENT, activebackground=self.PANEL_LIGHT,
            activeforeground=self.TEXT, relief="flat", bd=0,
            font=("Segoe UI", 8, "bold"), padx=12, pady=10, cursor="hand2",
        ).pack(side="left")

        # Retro instrument rail: segmented, low-cost canvas decoration.
        rail = tk.Canvas(main, height=7, bg=self.BACKGROUND,
                         highlightthickness=0, bd=0)
        rail.grid(row=0, column=0, sticky="sew", pady=(0, 3))
        rail.bind("<Configure>", lambda event: self._draw_command_rail(rail, event.width))

        chat_panel = tk.Frame(
            main, bg=self.PANEL, highlightthickness=1,
            highlightbackground=self.BORDER,
        )
        chat_panel.grid(row=1, column=0, sticky="nsew")
        chat_panel.grid_columnconfigure(0, weight=1)
        chat_panel.grid_rowconfigure(0, weight=1)

        transcript_frame = tk.Frame(chat_panel, bg=self.PANEL)
        transcript_frame.grid(row=0, column=0, sticky="nsew", padx=22, pady=(20, 10))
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
            font=("Segoe UI Semibold", 10, "bold"), spacing1=14, spacing3=5,
        )
        self.transcript.tag_configure(
            "user_name", foreground="#9fcaff",
            font=("Segoe UI Semibold", 10, "bold"), spacing1=14, spacing3=5,
        )
        self.transcript.tag_configure(
            "assistant_body", foreground=self.TEXT,
            font=("Segoe UI", 10), lmargin1=3, lmargin2=3, spacing3=10,
        )
        self.transcript.tag_configure(
            "user_body", foreground="#dceaff",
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

        composer_shell = tk.Frame(
            main, bg=self.PANEL, highlightthickness=1,
            highlightbackground=self.BORDER,
        )
        composer_shell.grid(row=2, column=0, sticky="ew", pady=(14, 0))
        composer_shell.grid_columnconfigure(0, weight=1)
        composer_top = tk.Frame(composer_shell, bg=self.PANEL)
        composer_top.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 0))
        tk.Label(
            composer_top, text="MESSAGE ALFRED", bg=self.PANEL,
            fg=self.MUTED, font=("Segoe UI", 7, "bold"),
        ).pack(side="left")
        tk.Label(
            composer_top, text="ENTER TO SEND", bg=self.PANEL,
            fg="#607796", font=("Segoe UI", 7, "bold"),
        ).pack(side="right")

        composer = tk.Frame(composer_shell, bg=self.PANEL)
        composer.grid(row=1, column=0, sticky="ew", padx=12, pady=(6, 12))
        composer.grid_columnconfigure(0, weight=1)
        self.input = tk.Entry(
            composer, bg=self.PANEL_LIGHT, fg=self.TEXT,
            insertbackground=self.TEXT, relief="flat", bd=0,
            font=("Segoe UI", 11), highlightthickness=1,
            highlightbackground=self.BORDER, highlightcolor=self.ACCENT,
        )
        self.input.grid(row=0, column=0, sticky="ew", ipady=13, padx=(0, 10))
        self.input.bind("<Return>", self._send_message)
        self.send_button = tk.Button(
            composer, text="Send  ➤", command=self._send_message,
            bg=self.ACCENT, fg="#041523", activebackground="#9beaff",
            activeforeground="#041523", relief="flat", bd=0,
            font=("Segoe UI Semibold", 10, "bold"), padx=20, pady=12,
            cursor="hand2",
        )
        self.send_button.grid(row=0, column=1)

        status_bar = tk.Frame(main, bg=self.BACKGROUND)
        status_bar.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        tk.Label(
            status_bar, textvariable=self.status, bg=self.BACKGROUND,
            fg=self.MUTED, font=("Segoe UI", 8, "bold"),
        ).pack(side="left")
        tk.Label(
            status_bar, text="ALFRED  ·  DHARANI DHARAN K.S.",
            bg=self.BACKGROUND, fg="#607796", font=("Segoe UI", 8),
        ).pack(side="right")

    def _draw_command_rail(self, canvas, width):
        """Redraw a thin, segmented instrument line only when resized."""
        canvas.delete("all")
        if width < 1:
            return
        canvas.create_line(0, 4, width, 4, fill=self.BORDER)
        canvas.create_line(0, 4, min(110, width), 4, fill=self.ACCENT, width=2)
        for x in range(118, min(width, 220), 12):
            canvas.create_line(x, 2, x + 5, 6, fill="#3886a6")

    def _section_label(self, parent, text, row):
        self.tk.Label(
            parent, text=text, bg=self.SIDEBAR, fg="#71819d",
            font=("Segoe UI", 8, "bold"),
        ).grid(row=row, column=0, sticky="w", padx=22, pady=(10, 8))

    def _sidebar_button(self, parent, text, command, row, primary=False):
        bg = self.ACCENT_DARK if primary else self.SIDEBAR
        fg = self.ACCENT if primary else "#c3cee0"
        button = self.tk.Button(
            parent, text=text, command=command, anchor="w",
            bg=bg, fg=fg, activebackground=self.PANEL_LIGHT,
            activeforeground=self.TEXT, relief="flat", bd=0,
            font=("Segoe UI", 9, "bold" if primary else "normal"),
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
