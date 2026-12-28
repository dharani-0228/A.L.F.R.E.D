"""ALFRED's lightweight orb and focused chat workspace."""
from __future__ import annotations
import queue
import threading
import tkinter as tk
from tkinter import ttk
from core.assistant_service import clear_conversation, respond_to_message
from core.command_processor import handle_command

BG, SIDE, PANEL, PANEL2 = "#0B1118", "#101923", "#121D28", "#192633"
BORDER, FG, MUTED, BLUE, BLUE_BG = "#263746", "#EDF3F8", "#91A0AD", "#80B9F6", "#203A54"
GREEN, USER, FONT = "#72C6A6", "#1B344A", "Segoe UI"
PLACEHOLDER = "Message ALFRED or enter a command…"


class AlfredDesktopApp:
    def __init__(self, root):
        self.root, self.mode = root, "auto"
        self.busy = self.voice_busy = self.closed = False
        self.events = queue.Queue()
        self.message_count = 0
        self.root.title("ALFRED — Personal Workspace")
        self.root.configure(bg=BG)
        self.root.minsize(920, 620)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self._style()
        self.shell = self._workspace()
        self._make_orb()
        self._show_orb()
        self.root.after(100, self._poll)

    def _style(self):
        s = ttk.Style(self.root)
        try: s.theme_use("clam")
        except tk.TclError: pass
        s.configure("A.Vertical.TScrollbar", background=PANEL2, troughcolor=BG,
                    bordercolor=BG, arrowcolor=MUTED, relief="flat")

    def _workspace(self):
        shell = tk.Frame(self.root, bg=BG)
        shell.grid_rowconfigure(1, weight=1); shell.grid_columnconfigure(0, weight=1)
        h = tk.Frame(shell, bg=PANEL, height=66, highlightthickness=1, highlightbackground=BORDER)
        h.grid(row=0, column=0, sticky="ew"); h.grid_propagate(False)
        tk.Label(h, text="ALFRED", bg=PANEL, fg=FG, font=(FONT, 13, "bold")).pack(side="left", padx=(24, 5), pady=16)
        tk.Label(h, text="PERSONAL WORKSPACE", bg=PANEL, fg=MUTED, font=(FONT, 7, "bold")).pack(side="left", pady=19)
        right = tk.Frame(h, bg=PANEL); right.pack(side="right", padx=20, pady=11)
        tk.Label(right, text="AI MODE", bg=PANEL, fg=MUTED, font=(FONT, 8, "bold")).pack(side="left", padx=(0, 8))
        self.mode_buttons = {}
        for mode in ("auto", "local", "cloud"):
            b = tk.Button(right, text=mode.upper(), command=lambda m=mode: self.select_mode(m),
                bg=BG, fg=MUTED, activebackground=BLUE_BG, activeforeground=FG,
                relief="flat", bd=0, padx=11, pady=7, font=(FONT, 8, "bold"), cursor="hand2")
            b.pack(side="left", padx=1); self.mode_buttons[mode] = b
        tk.Button(right, text="◉ ORB", command=self.collapse, bg=PANEL2, fg=MUTED,
            activebackground=BLUE_BG, activeforeground=BLUE, relief="flat", bd=0,
            padx=10, pady=7, font=(FONT, 8, "bold"), cursor="hand2").pack(side="left", padx=(9, 0))

        body = tk.Frame(shell, bg=BG); body.grid(row=1, column=0, sticky="nsew")
        body.grid_rowconfigure(0, weight=1); body.grid_columnconfigure(1, weight=1)
        self._sidebar(body)
        center = tk.Frame(body, bg=BG); center.grid(row=0, column=1, sticky="nsew")
        center.grid_rowconfigure(1, weight=1); center.grid_columnconfigure(0, weight=1)
        top = tk.Frame(center, bg=BG, height=52); top.grid(row=0, column=0, sticky="ew", padx=42); top.grid_propagate(False)
        tk.Label(top, text="CHAT", bg=BG, fg=FG, font=(FONT, 9, "bold")).pack(side="left", pady=17)
        self.indicator = tk.Label(top, text="● READY", bg=BG, fg=GREEN, font=(FONT, 8, "bold"))
        self.indicator.pack(side="right", pady=17)
        wrap = tk.Frame(center, bg=BG); wrap.grid(row=1, column=0, sticky="nsew", padx=26)
        wrap.grid_rowconfigure(0, weight=1); wrap.grid_columnconfigure(0, weight=1)
        self.chat = tk.Text(wrap, bg=BG, fg=FG, insertbackground=BLUE, relief="flat", bd=0,
            wrap="word", state="disabled", font=(FONT, 10), padx=30, pady=20)
        self.chat.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.chat.yview, style="A.Vertical.TScrollbar")
        sb.grid(row=0, column=1, sticky="ns"); self.chat.configure(yscrollcommand=sb.set)
        self.chat.tag_configure("assistant", foreground=BLUE, font=(FONT, 8, "bold"), spacing3=5)
        self.chat.tag_configure("user", foreground=BLUE, font=(FONT, 8, "bold"), spacing3=5)
        self.chat.tag_configure("body", foreground=FG, font=(FONT, 10), lmargin1=12, lmargin2=12, spacing3=12)
        self.chat.tag_configure("system", foreground=MUTED, font=(FONT, 9, "italic"), spacing3=12)
        self.welcome = tk.Frame(self.chat, bg=BG)
        tk.Label(self.welcome, text="What can I help you with?", bg=BG, fg=FG,
                 font=(FONT, 25, "bold")).pack(anchor="w", pady=(22, 8))
        tk.Label(self.welcome, text="Ask a question or give ALFRED a task on your computer.",
                 bg=BG, fg=MUTED, font=(FONT, 10)).pack(anchor="w")
        self.chat.configure(state="normal"); self.chat.window_create("end", window=self.welcome); self.chat.configure(state="disabled")

        compose = tk.Frame(center, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        compose.grid(row=2, column=0, sticky="ew", padx=64, pady=(10, 8)); compose.grid_columnconfigure(0, weight=1)
        self.entry = tk.Entry(compose, bg=PANEL, fg=MUTED, insertbackground=BLUE, relief="flat", bd=0, font=(FONT, 11))
        self.entry.grid(row=0, column=0, sticky="ew", padx=(16, 8), pady=16)
        self.entry.insert(0, PLACEHOLDER); self.entry.bind("<FocusIn>", self.clear_placeholder)
        self.entry.bind("<FocusOut>", self.restore_placeholder); self.entry.bind("<Return>", self.send)
        self.entry.bind("<Control-n>", lambda _e: self.new_chat())
        self.mic = tk.Button(compose, text="MIC", command=self.push_to_talk, bg=PANEL2, fg=MUTED,
            activebackground=BLUE_BG, activeforeground=BLUE, relief="flat", bd=0, padx=13, pady=10,
            font=(FONT, 8, "bold"), cursor="hand2")
        self.mic.grid(row=0, column=1, padx=(0, 7), pady=7)
        self.send_button = tk.Button(compose, text="SEND →", command=self.send, bg=BLUE, fg="#091522",
            activebackground="#A8D1F8", activeforeground="#091522", relief="flat", bd=0,
            padx=17, pady=10, font=(FONT, 8, "bold"), cursor="hand2")
        self.send_button.grid(row=0, column=2, padx=(0, 8), pady=7)
        tk.Label(center, text="ENTER TO SEND  ·  CTRL+N NEW CHAT  ·  MIC IS PUSH-TO-TALK",
                 bg=BG, fg="#687786", font=(FONT, 7)).grid(row=3, column=0, sticky="w", padx=70, pady=(0, 13))

        foot = tk.Frame(shell, bg=PANEL, height=29, highlightthickness=1, highlightbackground=BORDER)
        foot.grid(row=2, column=0, sticky="ew"); foot.grid_propagate(False)
        self.status = tk.Label(foot, text="ALFRED(auto): ready", bg=PANEL, fg=MUTED, font=(FONT, 8))
        self.status.pack(side="left", padx=16)
        self.route = tk.Label(foot, text="ROUTE: READY", bg=PANEL, fg=MUTED, font=(FONT, 8))
        self.route.pack(side="right", padx=16)
        self.update_mode_buttons()
        return shell

    def _sidebar(self, parent):
        side = tk.Frame(parent, bg=SIDE, width=220, highlightthickness=1, highlightbackground=BORDER)
        side.grid(row=0, column=0, sticky="ns"); side.grid_propagate(False)
        brand = tk.Frame(side, bg=SIDE); brand.pack(fill="x", padx=18, pady=(23, 24))
        mark = tk.Canvas(brand, width=34, height=34, bg=SIDE, highlightthickness=0); mark.pack(side="left", padx=(0, 10))
        mark.create_oval(3, 3, 31, 31, outline=BLUE, width=1.5); mark.create_oval(10, 10, 24, 24, outline="#557B9D")
        mark.create_oval(15, 15, 19, 19, fill=BLUE, outline="")
        tk.Label(brand, text="ALFRED", bg=SIDE, fg=FG, font=(FONT, 14, "bold")).pack(anchor="w", pady=(2, 0))
        tk.Label(brand, text="PERSONAL AI", bg=SIDE, fg=MUTED, font=(FONT, 7, "bold")).pack(anchor="w")
        self._nav_button(side, "＋   New conversation", self.new_chat, True).pack(fill="x", padx=12, pady=(0, 24))
        tk.Label(side, text="WORKSPACE", bg=SIDE, fg=MUTED, font=(FONT, 8, "bold")).pack(anchor="w", padx=20, pady=(0, 9))
        for icon, title, command in [
            ("◉", "Assistant", None), ("▧", "Understand screen", "understand screen"),
            ("⌕", "Find files", "find file "), ("▦", "Applications", "list apps"),
            ("◷", "Saved memories", "memories"), ("▤", "Open windows", "list windows")]:
            fn = (lambda value=command: self.quick(value)) if command else self.focus_chat
            self._nav_button(side, f"{icon}    {title}", fn).pack(fill="x", padx=7)
        spacer = tk.Frame(side, bg=SIDE); spacer.pack(fill="both", expand=True)
        tk.Frame(side, bg=BORDER, height=1).pack(fill="x", padx=16, pady=(0, 12))
        tk.Label(side, text="LOCAL-FIRST DESKTOP", bg=SIDE, fg=GREEN, font=(FONT, 7, "bold")).pack(anchor="w", padx=19)
        tk.Label(side, text="Screen inspection stays on this computer.\nMIC uses one-time online transcription.",
                 bg=SIDE, fg=MUTED, font=(FONT, 8), justify="left", wraplength=180).pack(anchor="w", padx=19, pady=(7, 10))
        tk.Label(side, text="CREATED BY  DHARANI DHARAN K.S.", bg=SIDE, fg="#637381",
                 font=(FONT, 6, "bold")).pack(anchor="w", padx=19, pady=(0, 15))

    def _nav_button(self, parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command, anchor="w", relief="flat", bd=0,
            padx=14, pady=10, bg=BLUE_BG if primary else SIDE, fg=FG if primary else MUTED,
            activebackground=BLUE_BG, activeforeground=BLUE, font=(FONT, 9, "bold" if primary else "normal"), cursor="hand2")

    def _make_orb(self):
        self.orb = tk.Canvas(self.root, width=88, height=88, bg=BG, highlightthickness=0, cursor="hand2")
        self.orb.create_oval(7, 7, 81, 81, outline="#315879", width=1.3, tags="halo")
        self.orb.create_oval(14, 14, 74, 74, outline=BLUE, width=1.2)
        self.orb.create_oval(25, 25, 63, 63, fill="#17334C", outline="#5D9AD0")
        self.orb.create_oval(35, 35, 53, 53, fill=BLUE, outline="")
        self.orb.bind("<Button-1>", lambda _e: self.open_workspace()); self.orb.bind("<Button-3>", self.orb_menu)
        self.phase = 0

    def _show_orb(self):
        self.shell.pack_forget()
        try:
            self.root.state("normal"); self.root.overrideredirect(True)
            self.root.wm_attributes("-topmost", True); self.root.wm_attributes("-transparentcolor", BG)
        except tk.TclError: pass
        x = max(0, self.root.winfo_screenwidth() - 118); y = max(0, self.root.winfo_screenheight() - 158)
        self.root.geometry(f"88x88+{x}+{y}"); self.orb.place(x=0, y=0, width=88, height=88)
        self.root.after(850, self.pulse_orb)

    def pulse_orb(self):
        if self.closed or not self.orb.winfo_exists() or not self.orb.winfo_ismapped(): return
        self.phase = (self.phase + 1) % 4; p = (0, 1, 2, 1)[self.phase]
        self.orb.coords("halo", 7-p, 7-p, 81+p, 81+p); self.root.after(850, self.pulse_orb)

    def open_workspace(self):
        try:
            self.orb.place_forget(); self.root.wm_attributes("-transparentcolor", "")
            self.root.overrideredirect(False); self.root.wm_attributes("-topmost", False)
            self.root.geometry("1280x820"); self.root.state("zoomed")
        except tk.TclError: pass
        self.shell.pack(fill="both", expand=True); self.focus_chat()

    def collapse(self):
        if not self.busy and not self.voice_busy: self._show_orb()

    def orb_menu(self, event):
        menu = tk.Menu(self.root, tearoff=False); menu.add_command(label="Open ALFRED workspace", command=self.open_workspace)
        menu.add_separator(); menu.add_command(label="Exit ALFRED", command=self.quit)
        try: menu.tk_popup(event.x_root, event.y_root)
        finally: menu.grab_release()

    def clear_placeholder(self, _event=None):
        if self.entry.get() == PLACEHOLDER:
            self.entry.delete(0, "end"); self.entry.configure(fg=FG)

    def restore_placeholder(self, _event=None):
        if not self.entry.get().strip(): self.entry.insert(0, PLACEHOLDER); self.entry.configure(fg=MUTED)

    def focus_chat(self):
        self.entry.focus_set(); self.clear_placeholder()

    def update_mode_buttons(self):
        for m, b in self.mode_buttons.items():
            b.configure(bg=BLUE_BG if m == self.mode else BG, fg=BLUE if m == self.mode else MUTED)

    def select_mode(self, mode):
        if self.busy: return
        self.mode = mode; self.update_mode_buttons(); self.set_status("Mode selected", "CONTROL")
        self.append("SYSTEM", f"{mode.upper()} mode selected.", "system")

    def set_status(self, message, route):
        self.status.configure(text=f"ALFRED({self.mode}): {message.lower()}")
        self.route.configure(text=f"ROUTE: {route.upper()}")
        working = route.upper() in {"PROCESSING", "VOICE"}
        self.indicator.configure(text="● WORKING" if working else "● READY", fg=BLUE if working else GREEN)

    def quick(self, command):
        if self.busy: return
        self.clear_placeholder(); self.entry.delete(0, "end"); self.entry.insert(0, command); self.entry.configure(fg=FG)
        self.send()

    def new_chat(self):
        if self.busy: return
        try: clear_conversation()
        except Exception: pass
        self.chat.configure(state="normal"); self.chat.delete("1.0", "end"); self.chat.configure(state="disabled")
        self.message_count = 0
        self.chat.configure(state="normal"); self.chat.window_create("end", window=self.welcome); self.chat.configure(state="disabled")
        self.entry.delete(0, "end"); self.entry.configure(fg=FG)
        self.set_status("Ready for a new conversation", "READY"); self.focus_chat()

    def append(self, sender, message, role="assistant"):
        self.chat.configure(state="normal")
        if self.message_count == 0:
            self.chat.delete("1.0", "end")
        self.message_count += 1
        if role == "user":
            self.chat.insert("end", "YOU\n", "user"); self.chat.insert("end", str(message) + "\n\n", "body")
        elif role == "system": self.chat.insert("end", sender.upper() + "  ·  " + str(message) + "\n\n", "system")
        else:
            self.chat.insert("end", "ALFRED\n", "assistant"); self.chat.insert("end", str(message) + "\n\n", "body")
        self.chat.configure(state="disabled"); self.chat.see("end")

    def send(self, _event=None, *, via_voice=False):
        if self.busy: return "break"
        message = self.entry.get().strip()
        if not message or message == PLACEHOLDER: return "break"
        self.append("YOU", message, "user"); self.entry.delete(0, "end"); self.entry.configure(fg=FG)
        self.set_busy(True)
        threading.Thread(target=self.process, args=(message, self.mode, via_voice), daemon=True).start()
        return "break"

    def process(self, message, mode, via_voice=False):
        try:
            cmd = handle_command(message, mode)
            if cmd is not None:
                if cmd.action == "mode": self.events.put(("mode", cmd.value, cmd.text))
                elif cmd.action == "exit": self.events.put(("exit",))
                elif cmd.action == "voice_on": self.events.put(("reply", "Background listening is off. Use MIC for one-time push-to-talk.", "control"))
                elif cmd.action == "voice_off": self.events.put(("reply", "No background microphone session is running.", "control"))
                else: self.events.put(("reply", cmd.text, "command"))
                return
            def route_changed(route): self.events.put(("route", str(route)))
            reply = respond_to_message(message, mode, on_route=route_changed)
            answer, route = str(getattr(reply, "text", reply)), str(getattr(reply, "route", mode))
            if via_voice:
                try:
                    from voice.voice_assistant import speak
                    speak(answer)
                except Exception: pass
            self.events.put(("reply", answer, route))
        except Exception as error: self.events.put(("reply", f"{type(error).__name__}: {error}", "error"))

    def push_to_talk(self):
        if self.busy or self.voice_busy: return
        self.voice_busy = True; self.mic.configure(state="disabled", text="MIC…", fg=BLUE)
        self.set_status("Listening for one command", "VOICE")
        threading.Thread(target=self.capture_voice, daemon=True).start()

    def capture_voice(self):
        try:
            from voice.voice_assistant import listen
            command = listen(timeout=5, phrase_time_limit=10)
            self.events.put(("voice_text", command) if command else ("voice_error", "No speech was recognised."))
        except Exception as error: self.events.put(("voice_error", str(error)))

    def set_busy(self, busy):
        self.busy = busy; state = "disabled" if busy else "normal"
        self.entry.configure(state=state); self.send_button.configure(state=state, text="WORKING…" if busy else "SEND →")
        self.mic.configure(state="disabled" if busy or self.voice_busy else "normal")
        if busy: self.set_status("Working on your request", "PROCESSING")

    def _poll(self):
        if self.closed: return
        try:
            while True:
                e = self.events.get_nowait(); kind = e[0]
                if kind == "reply":
                    _, msg, route = e; self.append("ALFRED", msg, "system" if route == "error" else "assistant")
                    self.set_status("Ready", route); self.set_busy(False)
                elif kind == "route": self.set_status("Working on your request", e[1])
                elif kind == "mode":
                    _, self.mode, msg = e; self.update_mode_buttons(); self.append("SYSTEM", msg, "system")
                    self.set_status("Ready", "CONTROL"); self.set_busy(False)
                elif kind == "voice_text":
                    self.voice_busy = False; self.mic.configure(state="normal", text="MIC", fg=MUTED)
                    self.entry.delete(0, "end"); self.entry.insert(0, e[1]); self.entry.configure(fg=FG); self.send(via_voice=True)
                elif kind == "voice_error":
                    self.voice_busy = False; self.mic.configure(state="normal", text="MIC", fg=MUTED)
                    self.append("VOICE", e[1], "system"); self.set_status("Ready", "VOICE")
                elif kind == "exit": self.quit(); return
        except queue.Empty: pass
        self.root.after(90, self._poll)

    def quit(self):
        self.closed = True
        try: self.root.destroy()
        except tk.TclError: pass


def launch():
    root = tk.Tk(); AlfredDesktopApp(root); root.mainloop()


if __name__ == "__main__": launch()
