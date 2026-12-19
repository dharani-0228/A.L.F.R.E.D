"""Native Tkinter desktop interface for ALFRED.

The interface uses only Python's standard library. Long-running AI and
computer-inspection work runs in a worker thread so the window stays responsive.
"""

from __future__ import annotations

import queue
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

    BACKGROUND = "#0b1020"
    SIDEBAR = "#10182b"
    PANEL = "#151f35"
    PANEL_LIGHT = "#1b2943"
    TEXT = "#edf3ff"
    MUTED = "#91a0ba"
    ACCENT = "#65d6c4"
    ACCENT_DARK = "#173d43"
    BORDER = "#273650"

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
        root.geometry("76x76+80+120")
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
        """Show a compact, draggable orb and expand it into a small action panel."""
        self.orb_expanded = False
        self.workspace_open = False
        self._orb_drag_start = None
        self._orb_drag_moved = False
        self._orb_canvas = self.tk.Canvas(
            self.root,
            width=76,
            height=76,
            bg=self.BACKGROUND,
            highlightthickness=0,
            bd=0,
        )
        self._orb_panel = self.tk.Frame(
            self.root,
            bg=self.PANEL,
            highlightthickness=1,
            highlightbackground=self.BORDER,
        )
        try:
            # Windows supports a transparent colour key, keeping the orb window compact.
            self.root.wm_attributes("-transparentcolor", self.BACKGROUND)
        except self.tk.TclError:
            # Other Tk builds keep the dark background as a safe visual fallback.
            pass
        self.root.wm_attributes("-topmost", True)
        self.root.overrideredirect(True)
        self._draw_floating_orb()
        self._build_orb_panel()
        self._orb_canvas.place(x=0, y=0, width=76, height=76)
        self._orb_canvas.bind("<ButtonPress-1>", self._orb_press)
        self._orb_canvas.bind("<B1-Motion>", self._orb_drag)
        self._orb_canvas.bind("<ButtonRelease-1>", self._orb_release)

    def _draw_floating_orb(self):
        """Draw a lightweight 2D energy orb; no image or 3D engine is required."""
        canvas = self._orb_canvas
        canvas.delete("all")
        canvas.create_oval(5, 5, 71, 71, outline="#123c70", width=2)
        canvas.create_oval(9, 9, 67, 67, outline="#1767a8", width=2)
        canvas.create_oval(14, 14, 62, 62, outline="#42b9ee", width=2)
        canvas.create_oval(19, 19, 57, 57, fill="#102b4a", outline="#8be5ff", width=2)
        canvas.create_oval(25, 25, 51, 51, fill="#164b76", outline="#6bd8ff", width=1)
        canvas.create_text(
            38, 38, text="A", fill="#e8faff",
            font=("Segoe UI Semibold", 16, "bold"),
        )

    def _build_orb_panel(self):
        """Create compact actions without opening another window."""
        tk = self.tk
        tk.Label(
            self._orb_panel, text="ALFRED", bg=self.PANEL, fg=self.TEXT,
            font=("Segoe UI Semibold", 15, "bold"),
        ).place(x=100, y=18)
        tk.Label(
            self._orb_panel, text="PERSONAL ASSISTANT", bg=self.PANEL,
            fg=self.MUTED, font=("Segoe UI", 8, "bold"),
        ).place(x=101, y=43)
        tk.Button(
            self._orb_panel, text="×", command=self._collapse_to_orb,
            bg=self.PANEL_LIGHT, fg=self.TEXT, activebackground=self.ACCENT_DARK,
            activeforeground=self.TEXT, relief="flat", bd=0,
            font=("Segoe UI", 13), cursor="hand2",
        ).place(x=294, y=17, width=28, height=28)

        actions = (
            ("Talk  ·  voice controls later", None),
            ("Type a message", lambda: self._open_full_workspace("type")),
            ("Desktop controls", lambda: self._open_full_workspace("desktop")),
            ("Files", lambda: self._open_full_workspace("files")),
            ("Settings", lambda: self._open_full_workspace("settings")),
        )
        for index, (label, command) in enumerate(actions):
            button = tk.Button(
                self._orb_panel,
                text=label,
                command=command,
                state="disabled" if command is None else "normal",
                anchor="w",
                bg=self.PANEL_LIGHT if command else self.SIDEBAR,
                fg=self.TEXT if command else self.MUTED,
                activebackground=self.ACCENT_DARK,
                activeforeground=self.TEXT,
                disabledforeground=self.MUTED,
                relief="flat",
                bd=0,
                font=("Segoe UI", 10),
                padx=15,
                cursor="hand2" if command else "arrow",
            )
            button.place(x=22, y=88 + index * 52, width=296, height=42)

        for widget in self._orb_panel.winfo_children()[:2]:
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
        self.root.geometry(f"340x370{window_x + dx:+d}{window_y + dy:+d}")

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
            self.root.geometry(f"76x76{window_x + dx:+d}{window_y + dy:+d}")

    def _orb_release(self, _event):
        if self._orb_drag_start is not None and not self._orb_drag_moved:
            self._expand_orb()
        self._orb_drag_start = None
        self._orb_drag_moved = False

    def _expand_orb(self):
        """Expand the orb into a compact control panel in the same window."""
        if self.orb_expanded or self.workspace_open:
            return
        center_x = self.root.winfo_x() + 38
        center_y = self.root.winfo_y() + 38
        self.orb_expanded = True
        self.root.geometry(f"340x370{center_x - 170:+d}{center_y - 185:+d}")
        self._orb_panel.place(x=0, y=0, width=340, height=370)
        self._orb_canvas.place(x=12, y=10, width=76, height=76)
        self.root.lift()

    def _open_full_workspace(self, action=None):
        """Open the existing workspace only when a user chooses a detailed action."""
        center_x = self.root.winfo_x() + self.root.winfo_width() // 2
        center_y = self.root.winfo_y() + self.root.winfo_height() // 2
        self.orb_expanded = False
        self.workspace_open = True
        self._orb_panel.place_forget()
        self._orb_canvas.place_forget()
        self.root.overrideredirect(False)
        self.root.minsize(900, 620)
        self.root.geometry(f"1180x760{center_x - 590:+d}{center_y - 380:+d}")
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
        self.root.geometry(f"76x76{center_x - 38:+d}{center_y - 38:+d}")
        self._orb_canvas.place(x=0, y=0, width=76, height=76)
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
        tk = self.tk
        self.root.grid_columnconfigure(1, weight=1)
        self.root.grid_rowconfigure(0, weight=1)

        sidebar = tk.Frame(self.root, bg=self.SIDEBAR, width=238)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.grid_columnconfigure(0, weight=1)

        brand = tk.Frame(sidebar, bg=self.SIDEBAR)
        brand.grid(row=0, column=0, sticky="ew", padx=22, pady=(26, 28))
        tk.Label(
            brand, text="A", bg=self.ACCENT_DARK, fg=self.ACCENT,
            font=("Segoe UI", 18, "bold"), width=2, height=1,
        ).pack(side="left", padx=(0, 11))
        brand_text = tk.Frame(brand, bg=self.SIDEBAR)
        brand_text.pack(side="left")
        tk.Label(
            brand_text, text="ALFRED", bg=self.SIDEBAR, fg=self.TEXT,
            font=("Segoe UI Semibold", 18),
        ).pack(anchor="w")
        tk.Label(
            brand_text, text="PERSONAL AI", bg=self.SIDEBAR, fg=self.MUTED,
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w", pady=(1, 0))

        self._section_label(sidebar, "WORKSPACE", 1)
        self._sidebar_button(sidebar, "＋   New conversation", self._new_chat, 2, primary=True)
        self._sidebar_button(sidebar, "▣   Understand screen", self._screen_action, 3)
        self._sidebar_button(sidebar, "▤   My memories", self._memory_action, 4)

        self._section_label(sidebar, "QUICK ACTIONS", 5)
        self._sidebar_button(sidebar, "↗   Open application", self._open_app_action, 6)
        self._sidebar_button(sidebar, "⌕   Find a file", self._find_file_action, 7)
        self._sidebar_button(sidebar, "▦   List applications", self._list_apps_action, 8)

        footer = tk.Frame(sidebar, bg=self.SIDEBAR)
        footer.grid(row=9, column=0, sticky="sew", padx=20, pady=20)
        tk.Frame(footer, bg=self.BORDER, height=1).pack(fill="x", pady=(0, 12))
        tk.Label(
            footer, text="PRIVATE BY DEFAULT", bg=self.SIDEBAR,
            fg=self.ACCENT, font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w")
        tk.Label(
            footer, text="Screen inspection stays local.", bg=self.SIDEBAR,
            fg=self.MUTED, font=("Segoe UI", 9), wraplength=185, justify="left",
        ).pack(anchor="w", pady=(5, 0))

        main = tk.Frame(self.root, bg=self.BACKGROUND)
        main.grid(row=0, column=1, sticky="nsew", padx=(0, 22), pady=18)
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(1, weight=1)

        header = tk.Frame(main, bg=self.BACKGROUND)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        header.grid_columnconfigure(0, weight=1)
        title_area = tk.Frame(header, bg=self.BACKGROUND)
        title_area.grid(row=0, column=0, sticky="w")
        tk.Label(
            title_area, text="Your personal workspace", bg=self.BACKGROUND,
            fg=self.TEXT, font=("Segoe UI Semibold", 19),
        ).pack(anchor="w")
        tk.Label(
            title_area, text="Think clearly. Get things done.", bg=self.BACKGROUND,
            fg=self.MUTED, font=("Segoe UI", 10),
        ).pack(anchor="w", pady=(3, 0))
        tk.Button(
            header, text="Collapse to orb", command=self._collapse_to_orb,
            bg=self.PANEL, fg=self.ACCENT, activebackground=self.PANEL_LIGHT,
            activeforeground=self.TEXT, relief="flat", bd=0,
            font=("Segoe UI", 9), padx=12, pady=7, cursor="hand2",
        ).grid(row=0, column=2, sticky="e", padx=(12, 0))

        mode_area = tk.Frame(header, bg=self.PANEL, padx=12, pady=8)
        mode_area.grid(row=0, column=1, sticky="e")
        tk.Label(
            mode_area, text="AI MODE", bg=self.PANEL, fg=self.MUTED,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left", padx=(0, 9))
        self.mode_picker = self.ttk.Combobox(
            mode_area, textvariable=self.mode, values=("auto", "local", "cloud"),
            state="readonly", width=9, style="Alfred.TCombobox",
        )
        self.mode_picker.pack(side="left")
        self.mode_picker.bind("<<ComboboxSelected>>", self._mode_changed)

        chat_panel = tk.Frame(
            main, bg=self.PANEL, highlightthickness=1,
            highlightbackground=self.BORDER,
        )
        chat_panel.grid(row=1, column=0, sticky="nsew")
        chat_panel.grid_columnconfigure(0, weight=1)
        chat_panel.grid_rowconfigure(0, weight=1)

        transcript_frame = tk.Frame(chat_panel, bg=self.PANEL)
        transcript_frame.grid(row=0, column=0, sticky="nsew", padx=22, pady=(20, 8))
        transcript_frame.grid_columnconfigure(0, weight=1)
        transcript_frame.grid_rowconfigure(0, weight=1)

        self.transcript = tk.Text(
            transcript_frame, wrap="word", state="disabled",
            bg=self.PANEL, fg=self.TEXT, insertbackground=self.TEXT,
            relief="flat", borderwidth=0, padx=8, pady=8,
            font=("Segoe UI", 10), spacing1=3, spacing3=8,
        )
        self.transcript.grid(row=0, column=0, sticky="nsew")
        scrollbar = tk.Scrollbar(
            transcript_frame, command=self.transcript.yview,
            bg=self.PANEL, troughcolor=self.PANEL, relief="flat",
        )
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.transcript.configure(yscrollcommand=scrollbar.set)
        self.transcript.tag_configure(
            "assistant_name", foreground=self.ACCENT,
            font=("Segoe UI Semibold", 10), spacing1=13, spacing3=4,
        )
        self.transcript.tag_configure(
            "user_name", foreground="#9dc4ff",
            font=("Segoe UI Semibold", 10), spacing1=13, spacing3=4,
        )
        self.transcript.tag_configure(
            "assistant_body", foreground=self.TEXT,
            font=("Segoe UI", 10), lmargin1=2, lmargin2=2, spacing3=8,
        )
        self.transcript.tag_configure(
            "user_body", foreground="#dce9ff",
            font=("Segoe UI", 10), lmargin1=2, lmargin2=2, spacing3=8,
        )
        self.transcript.tag_configure(
            "system_body", foreground=self.MUTED,
            font=("Segoe UI", 9, "italic"), lmargin1=2, lmargin2=2, spacing3=8,
        )

        composer = tk.Frame(chat_panel, bg=self.PANEL)
        composer.grid(row=1, column=0, sticky="ew", padx=22, pady=(8, 14))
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
            bg=self.ACCENT, fg="#08201f", activebackground="#8ce6d8",
            activeforeground="#08201f", relief="flat", bd=0,
            font=("Segoe UI Semibold", 10), padx=19, pady=12, cursor="hand2",
        )
        self.send_button.grid(row=0, column=1)

        status_bar = tk.Frame(main, bg=self.BACKGROUND)
        status_bar.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        tk.Label(
            status_bar, textvariable=self.status, bg=self.BACKGROUND,
            fg=self.MUTED, font=("Segoe UI", 8, "bold"),
        ).pack(side="left")
        tk.Label(
            status_bar, text="ALFRED · DHARANI DHARAN K.S.",
            bg=self.BACKGROUND, fg=self.MUTED, font=("Segoe UI", 8),
        ).pack(side="right")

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

    def _append_message(self, sender, message, kind="assistant"):
        self.transcript.configure(state="normal")
        name_tag = "user_name" if kind == "user" else "assistant_name"
        body_tag = "user_body" if kind == "user" else (
            "system_body" if kind == "system" else "assistant_body"
        )
        self.transcript.insert("end", f"{sender}\n", name_tag)
        self.transcript.insert("end", f"{message}\n", body_tag)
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
        if lowered in ("inspect active window", "inspect window"):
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
        if lowered.startswith("find text "):
            from computer.screen_vision import find_text_on_screen
            phrase = message[len("find text "):].strip()
            if not phrase:
                return "Enter the text you want me to find."
            matches = find_text_on_screen(phrase)
            return "\n".join(
                f"({line['left']}, {line['top']}) {line['text']}"
                for line in matches
            ) if matches else f"I couldn't find '{phrase}' on the screen."
        if lowered.startswith(("find file ", "search file ")):
            from computer.file_access import search_files
            query = message.split(maxsplit=2)[-1]
            matches = search_files(query)
            return "\n".join(matches) if matches else "No matching files were found."
        if lowered.startswith("read file "):
            from computer.file_access import read_text_file
            return read_text_file(message[len("read file "):].strip().strip('"'))
        if lowered.startswith("open file "):
            from computer.file_access import open_file
            return open_file(message[len("open file "):].strip().strip('"'))
        if lowered.startswith(("open ", "launch ", "start ")):
            from computer.app_discovery import open_discovered_application
            _verb, app_name = message.split(maxsplit=1)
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
        if lowered == "memory history":
            from memory.long_term_memory import get_memory_history
            history = get_memory_history()
            return "\n\n".join(
                f"Memory #{row[0]} · {row[2]} · {row[3]}\n{row[1]}"
                for row in history
            ) if history else "There are no archived memory versions."
        if lowered.startswith("find icon "):
            from computer.visual_detection import find_template_on_screen
            result = find_template_on_screen(message[len("find icon "):].strip())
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
