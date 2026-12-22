"""JARVIS-style HUD building blocks for ALFRED's desktop interface.

Everything here draws with plain Tkinter canvas primitives, so no extra
packages are needed. Tkinter itself is never imported at module level: widgets
receive the ``tkinter`` module from the caller, which keeps the animation and
layout logic importable (and testable) without a display.

Contents
--------
Palette        colour tokens for the whole HUD
HudFonts       font roles, with graceful fallbacks if bundled fonts are missing
OrbCore        the animated arc-reactor orb (idle/listening/thinking/speaking...)
HudFrame       chamfered panel frame with accent corner brackets
HudStage       the orb centrepiece flanked by live telemetry read-outs
"""

from __future__ import annotations

import math
import random
import sys
from dataclasses import dataclass
from pathlib import Path

FONT_DIR = Path(__file__).resolve().parent / "assets" / "fonts"


# --------------------------------------------------------------------------
# Colour helpers and palette
# --------------------------------------------------------------------------

def _rgb(color: str):
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


def mix(a: str, b: str, t: float) -> str:
    """Blend colour ``a`` towards colour ``b`` by ``t`` (0..1)."""
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    ar, ag, ab = _rgb(a)
    br, bg, bb = _rgb(b)
    return "#%02x%02x%02x" % (
        round(ar + (br - ar) * t),
        round(ag + (bg - ag) * t),
        round(ab + (bb - ab) * t),
    )


def clamp01(value: float) -> float:
    return 0.0 if value < 0 else 1.0 if value > 1 else value


@dataclass(frozen=True)
class Palette:
    """Dark navy base, cyan as the primary accent, amber for alerts."""

    background: str = "#050a12"   # also the Windows transparent colour key
    nav: str = "#070e1a"
    panel: str = "#0a1523"
    panel_light: str = "#10223a"
    grid: str = "#0a1828"
    line: str = "#17445f"
    accent: str = "#3de6ff"
    accent_soft: str = "#8df3ff"
    accent_dark: str = "#0d3a52"
    text: str = "#d6f4ff"
    muted: str = "#6b90a6"
    amber: str = "#ffb02e"
    danger: str = "#ff5d5d"


PALETTE = Palette()


# --------------------------------------------------------------------------
# Fonts
# --------------------------------------------------------------------------

def register_private_fonts(directory: Path = FONT_DIR) -> set:
    """Make the bundled fonts available to this process on Windows.

    Fonts are registered privately (FR_PRIVATE), so nothing is installed
    system-wide and they disappear when ALFRED exits. On other platforms the
    fonts are used only if the user has installed them.
    """
    loaded = set()
    if not sys.platform.startswith("win"):
        return loaded
    try:
        import ctypes

        add_font = ctypes.windll.gdi32.AddFontResourceExW
        for path in sorted(Path(directory).glob("*.ttf")):
            if add_font(str(path), 0x10, 0):
                loaded.add(path.name)
    except Exception:
        pass
    return loaded


class HudFonts:
    """Named font roles: display (titles), body, label (caps) and mono."""

    def __init__(self, display, body, label, mono, label_bold=True):
        self.display = display
        self.body = body
        self.label = label
        self.mono = mono
        self.label_bold = label_bold

    def d(self, size, bold=False):
        return (self.display, size, "bold") if bold else (self.display, size)

    def b(self, size, style=""):
        return (self.body, size, style) if style else (self.body, size)

    def l(self, size):
        return (self.label, size, "bold") if self.label_bold else (self.label, size)

    def m(self, size):
        return (self.mono, size)


def resolve_fonts(root=None) -> HudFonts:
    """Pick the HUD fonts, falling back to Bahnschrift / Segoe UI / Consolas."""
    loaded = register_private_fonts()
    try:
        from tkinter import font as tkfont

        families = set(tkfont.families(root))
    except Exception:
        families = set()

    def pick(name, filename, *fallbacks):
        if name in families or filename in loaded:
            return name, True
        for fallback in fallbacks:
            if fallback in families:
                return fallback, False
        return fallbacks[-1], False

    display, _ = pick("Orbitron", "Orbitron-Variable.ttf",
                      "Bahnschrift", "Segoe UI Semibold", "Helvetica")
    body, _ = pick("Rajdhani Medium", "Rajdhani-Medium.ttf",
                   "Rajdhani", "Bahnschrift", "Segoe UI", "Helvetica")
    label, _ = pick("Rajdhani", "Rajdhani-Bold.ttf",
                    "Bahnschrift", "Segoe UI", "Helvetica")
    mono, _ = pick("Share Tech Mono", "ShareTechMono-Regular.ttf",
                   "Consolas", "Courier New", "Courier")
    return HudFonts(display, body, label, mono)


# --------------------------------------------------------------------------
# The orb
# --------------------------------------------------------------------------

# Target animation parameters for each state. Values are eased towards at
# runtime, so changing state never makes the orb jump.
#   spin    rotation speed of tick ring, arcs and coil highlight
#   scan    speed of the radar-style scanning arcs
#   pulse   breathing / flicker frequency in Hz
#   amp     size of the core's breathing
#   wave    strength of the radial waveform (speaking)
#   tighten rings contract slightly (listening)
#   warm    0 = cyan, 1 = amber (alert)
STATE_PARAMS = {
    "boot":      dict(spin=3.4, scan=2.6, pulse=1.8, amp=0.10, wave=0.0, tighten=0.0, warm=0.0),
    "idle":      dict(spin=0.30, scan=0.55, pulse=0.28, amp=0.045, wave=0.0, tighten=0.0, warm=0.0),
    "listening": dict(spin=0.75, scan=0.90, pulse=1.30, amp=0.075, wave=0.30, tighten=1.0, warm=0.0),
    "thinking":  dict(spin=2.20, scan=4.20, pulse=3.00, amp=0.090, wave=0.0, tighten=0.0, warm=0.0),
    "speaking":  dict(spin=0.80, scan=1.20, pulse=1.00, amp=0.050, wave=1.0, tighten=0.0, warm=0.0),
    "alert":     dict(spin=0.50, scan=0.80, pulse=2.40, amp=0.070, wave=0.0, tighten=0.0, warm=1.0),
}

# Layer radii as a fraction of the orb radius.
R_DISC = 0.93
R_TICK_OUT, R_TICK_SHORT, R_TICK_LONG = 0.90, 0.86, 0.82
R_ARC, R_THIN, R_SCAN = 0.77, 0.72, 0.675
R_WAVE_IN, R_WAVE_OUT = 0.47, 0.63
R_COIL_IN, R_COIL_OUT = 0.29, 0.43
R_CORE = 0.27

WAVE_BARS = 48
COIL_COUNT = 10


class OrbCore:
    """An animated arc-reactor core drawn with native canvas items.

    Items are created once and then only re-configured on each frame, which
    keeps the animation cheap enough for a plain Tk canvas. Call ``tick(dt)``
    from a timer; call ``set_state`` whenever ALFRED's activity changes.
    """

    def __init__(self, canvas, cx, cy, radius, *, background, accent=None,
                 amber=None, compact=False, tag="orbcore", boot=False):
        palette = PALETTE
        self.canvas = canvas
        self.bg = background
        self.accent = accent or palette.accent
        self.amber = amber or palette.amber
        self.compact = compact
        self.tag = tag
        self.state = "boot" if boot else "idle"
        self.params = dict(STATE_PARAMS[self.state])
        self.target = dict(self.params)
        self.t = 0.0
        self.phase = 0.0
        self.rot_ticks = self.rot_arcs = self.rot_scan = self.rot_coil = 0.0
        self.appear = 0.0 if boot else 1.0
        self.boot_done = not boot
        self._ext_level = None
        self._bars = [0.0] * (WAVE_BARS // 2 + 1)
        self._wave_visible = None
        self._last_palette_key = None
        self.build(cx, cy, radius)

    # -- construction ------------------------------------------------------
    def build(self, cx, cy, radius):
        """(Re)create every canvas item for the given centre and radius."""
        self.canvas.delete(self.tag)
        self.cx, self.cy, self.R = cx, cy, radius
        c, R, bg, tag = self.canvas, radius, self.bg, (self.tag,)
        compact = self.compact
        self._last_palette_key = None

        # Outer halo, then a solid backing disc so the orb is opaque even when
        # the window uses a colour key for transparency.
        self._halo = []
        for i in range(4):
            r = R * (0.995 - 0.02 * i)
            self._halo.append(c.create_oval(
                cx - r, cy - r, cx + r, cy + r, outline=bg, width=1, tags=tag))
        r = R * R_DISC
        self._disc = c.create_oval(
            cx - r, cy - r, cx + r, cy + r,
            fill="#0a2238", outline="", tags=tag)

        # Tick ring.
        count = 24 if compact else 72
        long_every = 4 if compact else 6
        self._ticks = []
        for i in range(count):
            angle = math.tau * i / count
            is_long = i % long_every == 0
            item = c.create_line(
                cx, cy, cx, cy, fill=bg,
                width=2 if (is_long and not compact) else 1, tags=tag)
            self._ticks.append((math.cos(angle), math.sin(angle), is_long, item))

        # Segmented arc ring.
        arc_width = max(2, round(R * 0.04))
        self._arc_count = 2 if compact else 3
        self._arc_extent = 110 if compact else 78
        r = R * R_ARC
        self._arcs = [
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=0,
                         extent=self._arc_extent, style="arc", outline=bg,
                         width=arc_width, tags=tag)
            for _ in range(self._arc_count)
        ]
        r = R * R_THIN
        self._thin = c.create_oval(
            cx - r, cy - r, cx + r, cy + r, outline=bg, width=1, tags=tag)

        # Radar-style scanning arcs: a bright head with fading trails.
        r = R * R_SCAN
        scan_width = max(2, round(R * 0.03))
        self._scan = [
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=0, extent=30,
                         style="arc", outline=bg, width=scan_width, tags=tag)
            for _ in range(1 if compact else 4)
        ]

        # Radial waveform (speaking) and reactor coils.
        self._wave = []
        self._coils = []
        if not compact:
            for i in range(WAVE_BARS):
                self._wave.append(c.create_line(
                    cx, cy, cx, cy, fill=bg, width=2, state="hidden", tags=tag))
            self._wave_visible = False
            span, gap = 26.0, 360.0 / COIL_COUNT - 26.0
            for i in range(COIL_COUNT):
                start = i * (span + gap)
                points = []
                for k in range(5):
                    a = math.radians(start + span * k / 4)
                    points += [cx + R * R_COIL_OUT * math.cos(a),
                               cy - R * R_COIL_OUT * math.sin(a)]
                for k in range(4, -1, -1):
                    a = math.radians(start + span * k / 4)
                    points += [cx + R * R_COIL_IN * math.cos(a),
                               cy - R * R_COIL_IN * math.sin(a)]
                centre_angle = start + span / 2
                self._coils.append((centre_angle, c.create_polygon(
                    points, fill=bg, outline="", tags=tag)))

        # Glowing core: nested discs from dark blue to white.
        self._core_ring = c.create_oval(0, 0, 0, 0, outline=bg, width=1, tags=tag)
        self._core = [c.create_oval(0, 0, 0, 0, fill=bg, outline="", tags=tag)
                      for _ in range(7)]
        self._place_core(1.0)

    # -- public API --------------------------------------------------------
    def set_state(self, state):
        if state not in STATE_PARAMS:
            raise ValueError(f"Unknown orb state: {state!r}")
        self.state = state
        self.target = dict(STATE_PARAMS[state])

    def set_level(self, level):
        """Drive the waveform from a real audio level (0..1); None = simulated."""
        self._ext_level = None if level is None else clamp01(float(level))

    def delete(self):
        self.canvas.delete(self.tag)

    # -- animation ---------------------------------------------------------
    def tick(self, dt):
        dt = max(0.0, min(dt, 0.1))
        self.t += dt
        ease = 1 - math.exp(-dt * 5.0)
        p = self.params
        for key, goal in self.target.items():
            p[key] += (goal - p[key]) * ease

        if not self.boot_done:
            self.appear = min(1.0, self.appear + dt / 1.8)
            if self.appear >= 1.0:
                self.boot_done = True
                if self.state == "boot":
                    self.set_state("idle")

        self.phase += dt * p["pulse"] * math.tau
        self.rot_ticks += dt * 9.0 * p["spin"]
        self.rot_arcs -= dt * 38.0 * p["spin"]
        self.rot_scan += dt * 75.0 * p["scan"]
        self.rot_coil += dt * 45.0 * p["spin"]
        self._render()

    def _layer(self, index):
        """Fade-in factor (0..1) for a layer during the boot animation."""
        if self.appear >= 1.0:
            return 1.0
        return clamp01((self.appear - index * 0.12) / 0.32)

    def _render(self):
        c, cx, cy, R, bg = self.canvas, self.cx, self.cy, self.R, self.bg
        p = self.params
        pulse = 0.5 + 0.5 * math.sin(self.phase)
        glow = 0.80 + 0.20 * pulse
        acc = mix(self.accent, self.amber, p["warm"])

        # Palette-dependent colours only change with the warm/cool blend.
        key = round(p["warm"], 2)
        palette_changed = key != self._last_palette_key
        self._last_palette_key = key

        # Halo.
        halo_gain = self._layer(6)
        for i, item in enumerate(self._halo):
            c.itemconfigure(item, outline=mix(
                bg, acc, (0.60 - 0.12 * i) * glow * halo_gain))

        # Tick ring.
        tick_gain = self._layer(5)
        cr, sr = math.cos(math.radians(self.rot_ticks)), math.sin(math.radians(self.rot_ticks))
        r_out = R * R_TICK_OUT
        for c0, s0, is_long, item in self._ticks:
            cs, sn = c0 * cr - s0 * sr, s0 * cr + c0 * sr
            r_in = R * (R_TICK_LONG if is_long else R_TICK_SHORT)
            c.coords(item, cx + r_in * cs, cy - r_in * sn,
                     cx + r_out * cs, cy - r_out * sn)
            if palette_changed or tick_gain < 1.0:
                c.itemconfigure(item, fill=mix(
                    bg, acc, (0.62 if is_long else 0.26) * tick_gain))

        # Segmented arcs (counter-rotating), contracting when listening.
        arc_gain = self._layer(4)
        r = R * (R_ARC - 0.03 * p["tighten"] * (0.6 + 0.4 * pulse))
        gap = 360.0 / self._arc_count
        for i, item in enumerate(self._arcs):
            c.coords(item, cx - r, cy - r, cx + r, cy + r)
            c.itemconfigure(item, start=self.rot_arcs + i * gap,
                            outline=mix(bg, acc, (0.65 + 0.35 * glow) * arc_gain))
        if palette_changed or arc_gain < 1.0:
            c.itemconfigure(self._thin, outline=mix(bg, acc, 0.20 * arc_gain))

        # Scanning arcs: longer and brighter while thinking.
        scan_gain = self._layer(3)
        busy = clamp01((p["scan"] - 0.9) / 3.0)
        head = 26 + 36 * busy
        for i, item in enumerate(self._scan):
            lag = i * (head + 6)
            level = (1.0, 0.55, 0.3, 0.14)[i]
            c.itemconfigure(
                item, start=self.rot_scan - lag, extent=head,
                outline=mix(bg, mix(acc, "#ffffff", 0.45 if i == 0 else 0.0),
                            level * (0.6 + 0.4 * glow) * scan_gain))

        # Radial waveform.
        if self._wave:
            self._update_wave(acc=acc, gain=self._layer(2))

        # Reactor coils: a highlight chases around the ring.
        coil_gain = self._layer(1)
        for centre, item in self._coils:
            delta = math.radians(centre - self.rot_coil)
            heat = max(0.0, math.cos(delta)) ** 3
            c.itemconfigure(item, fill=mix(
                bg, acc, (0.24 + 0.70 * heat * glow) * coil_gain))

        # Core.
        core_gain = self._layer(0)
        scale = 1.0 + p["amp"] * (pulse - 0.5) * 2.0
        scale *= 0.25 + 0.75 * core_gain
        self._place_core(scale)
        ring_color = mix(bg, acc, 0.45 * glow * core_gain)
        c.itemconfigure(self._core_ring, outline=ring_color)
        dark = mix(bg, acc, 0.28)
        for k, item in enumerate(self._core):
            fraction = k / (len(self._core) - 1)
            base = mix(dark, acc, min(1.0, fraction * 1.6))
            base = mix(base, "#ffffff", max(0.0, fraction - 0.45) * 1.7)
            c.itemconfigure(item, fill=mix(bg, base, 0.35 + 0.65 * glow * core_gain))

    def _place_core(self, scale):
        c, cx, cy, R = self.canvas, self.cx, self.cy, self.R
        ring = R * (R_CORE + 0.035) * scale
        c.coords(self._core_ring, cx - ring, cy - ring, cx + ring, cy + ring)
        for k, item in enumerate(self._core):
            r = R * R_CORE * (1 - k * 0.13) * scale
            c.coords(item, cx - r, cy - r, cx + r, cy + r)

    def _update_wave(self, acc, gain):
        c, cx, cy, R, bg = self.canvas, self.cx, self.cy, self.R, self.bg
        strength = self.params["wave"] * gain
        if self._ext_level is not None:
            base = self._ext_level
        else:
            base = (0.45 + 0.55 * (0.5 + 0.5 * math.sin(self.t * 2.7))) * \
                   (0.7 + 0.3 * math.sin(self.t * 1.3 + 1.0))
        half = WAVE_BARS // 2
        for j in range(half + 1):
            goal = strength * base * (
                0.35 + 0.65 * abs(math.sin(self.t * 6.5 + j * 0.55
                                           + 1.7 * math.sin(self.t * 1.9 + j * 0.3))))
            goal += strength * 0.15 * random.random()
            self._bars[j] += (goal - self._bars[j]) * 0.45
        visible = strength > 0.02 or max(self._bars) > 0.02
        if visible != self._wave_visible:
            self._wave_visible = visible
            for item in self._wave:
                c.itemconfigure(item, state="normal" if visible else "hidden")
        if not visible:
            return
        r_in = R * R_WAVE_IN
        reach = R * (R_WAVE_OUT - R_WAVE_IN)
        for i, item in enumerate(self._wave):
            level = self._bars[i if i <= half else WAVE_BARS - i]
            angle = math.tau * i / WAVE_BARS
            ca, sa = math.cos(angle), math.sin(angle)
            r_out = r_in + 1.5 + level * reach
            c.coords(item, cx + r_in * ca, cy - r_in * sa,
                     cx + r_out * ca, cy - r_out * sa)
            c.itemconfigure(item, fill=mix(bg, mix(acc, "#ffffff", level * 0.5),
                                           0.35 + 0.65 * level))


# --------------------------------------------------------------------------
# Frames
# --------------------------------------------------------------------------

class HudFrame:
    """A panel with chamfered corners and accent brackets.

    ``body`` is the frame to put content in. When ``title`` is given a slim
    header strip is added; put extra controls in ``header``. The outer frame
    is reached through ``grid``/``pack``/``place``, which are forwarded.
    """

    def __init__(self, tk, parent, palette=PALETTE, *, title=None,
                 title_font=None, chamfer=12, pad=9, canvas_bg=None,
                 plate=None, accent=None, line=None):
        self.tk = tk
        self.palette = palette
        self.chamfer = chamfer
        self.pad = pad
        self._line = line or palette.line
        self._accent = accent or palette.accent
        self._canvas_bg = canvas_bg or palette.background
        plate = plate or palette.panel
        self.outer = tk.Frame(parent, bg=self._canvas_bg)
        self.canvas = tk.Canvas(self.outer, bg=self._canvas_bg,
                                highlightthickness=0, bd=0)
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)

        top = pad
        self.header = None
        self.title_label = None
        if title is not None:
            self.header = tk.Frame(self.outer, bg=plate)
            self.header.place(x=pad, y=pad, relwidth=1, width=-2 * pad, height=30)
            self.title_label = tk.Label(
                self.header, text=title, bg=plate, fg=self._accent,
                font=title_font or ("Segoe UI", 9, "bold"))
            self.title_label.pack(side="left", padx=(12, 0))
            tk.Frame(self.header, bg=self._line, height=1).place(
                x=0, rely=1.0, y=-1, relwidth=1)
            top = pad + 30
        self.body = tk.Frame(self.outer, bg=plate)
        self.body.place(x=pad, y=top, relwidth=1, relheight=1,
                        width=-2 * pad, height=-(top + pad))
        self.canvas.bind("<Configure>", self._redraw)

    def __getattr__(self, name):
        # Only called for attributes not found normally: forward geometry
        # management (grid, pack, place, ...) to the outer frame.
        if name == "outer":
            raise AttributeError(name)
        return getattr(self.outer, name)

    def _redraw(self, event):
        w, h, c, canvas = event.width, event.height, self.chamfer, self.canvas
        canvas.delete("all")
        if w < 4 * c or h < 4 * c:
            return
        canvas.create_polygon(
            [c, 1, w - 1, 1, w - 1, h - c, w - c, h - 1, 1, h - 1, 1, c],
            outline=self._line, fill="", width=1)
        bracket = 18
        canvas.create_line(w - 1 - bracket, 1, w - 1, 1, w - 1, 1 + bracket,
                           fill=self._accent, width=2)
        canvas.create_line(1, h - 1 - bracket, 1, h - 1, 1 + bracket, h - 1,
                           fill=self._accent, width=2)
        canvas.create_line(1, c, c, 1, fill=self._accent, width=2)
        canvas.create_line(w - 1, h - c, w - c, h - 1, fill=self._accent, width=2)


# --------------------------------------------------------------------------
# Stage: the orb centrepiece with live read-outs either side
# --------------------------------------------------------------------------

GAUGE_SEGMENTS = 22


class HudStage:
    """Orb in the middle, system vitals on the left, core status on the right."""

    GAUGES = (("cpu", "CPU LOAD"), ("ram", "MEMORY"), ("disk", "STORAGE"))
    INFO = (("engine", "ENGINE"), ("route", "LAST ROUTE"),
            ("memory", "LONG-TERM MEMORY"), ("uptime", "UPTIME"))

    def __init__(self, canvas, fonts, palette=PALETTE, boot=False):
        self.canvas = canvas
        self.fonts = fonts
        self.p = palette
        self.orb = None
        self._boot = boot
        self._values = {"cpu": None, "ram": None, "disk": None}
        self._info = {"engine": "AUTO", "route": "--",
                      "memory": "--", "uptime": "00:00:00"}
        self._caption_text, self._caption_level = "STANDBY", "ok"
        self._activity = 0.0
        self._dots = []
        self._size = (0, 0)
        self._gauge_items = {}
        self._info_items = {}
        self._caption_item = None
        self.t = 0.0

    # -- public API --------------------------------------------------------
    def set_state(self, state):
        if self.orb:
            self.orb.set_state(state)
        self._activity = {"thinking": 1.0, "speaking": 0.6, "boot": 1.0,
                          "listening": 0.3}.get(state, 0.0)

    def set_level(self, level):
        if self.orb:
            self.orb.set_level(level)

    def set_caption(self, text, level="ok"):
        self._caption_text, self._caption_level = text, level
        self._apply_caption()

    def set_metrics(self, cpu=None, ram=None, disk=None):
        self._values = {"cpu": cpu, "ram": ram, "disk": disk}
        self._apply_gauges()

    def set_info(self, **values):
        self._info.update({k: str(v) for k, v in values.items() if k in self._info})
        self._apply_info()

    # -- layout ------------------------------------------------------------
    def relayout(self, width, height):
        if width < 200 or height < 100:
            return
        self._size = (width, height)
        c, p, f = self.canvas, self.p, self.fonts
        c.delete("all")
        self._gauge_items, self._info_items, self._dots = {}, {}, []

        label_zone = 24
        cx = width / 2
        cy = (height - label_zone) / 2 + 4
        radius = max(40, min((height - label_zone) / 2 - 6, 118))

        # Faint grid and rulers give the stage depth.
        for x in range(0, width, 48):
            c.create_line(x, 0, x, height, fill=p.grid)
        for y in range(0, height, 48):
            c.create_line(0, y, width, y, fill=p.grid)
        for x in range(0, width, 12):
            tall = 6 if x % 60 == 0 else 3
            c.create_line(x, height - 1, x, height - 1 - tall, fill=p.line)

        # Corner brackets.
        b = 16
        for x, y, dx, dy in ((2, 2, 1, 1), (width - 2, 2, -1, 1),
                             (2, height - 2, 1, -1), (width - 2, height - 2, -1, -1)):
            c.create_line(x + dx * b, y, x, y, x, y + dy * b, fill=p.accent, width=2)

        plate_w = cx - radius - 70 - 10
        if plate_w >= 150:
            self._build_left(10, 8, 10 + plate_w, height - label_zone, cy, radius)
            self._build_right(width - 10 - plate_w, 8, width - 10,
                              height - label_zone, cy, radius)

        # Orb and its caption.
        if self.orb is None:
            self.orb = OrbCore(c, cx, cy, radius, background=p.background,
                               boot=self._boot, tag="orbcore")
        else:
            self.orb.build(cx, cy, radius)
        self._caption_item = c.create_text(
            cx, height - 11, text="", fill=p.accent, font=f.l(10), tags="caption")
        self._apply_caption()
        self._apply_gauges()
        self._apply_info()

    def _plate(self, x0, y0, x1, y1, notch_left):
        c, p, k = self.canvas, self.p, 12
        if notch_left:   # chamfer on the outer-top corner
            pts = [x0 + k, y0, x1, y0, x1, y1 - k, x1 - k, y1, x0, y1, x0, y0 + k]
        else:
            pts = [x0, y0, x1 - k, y0, x1, y0 + k, x1, y1, x0 + k, y1, x0, y1 - k]
        c.create_polygon(pts, fill=p.panel, outline=p.line)
        c.create_line(x0 + (k if notch_left else 0), y0 + 1,
                      x0 + (k if notch_left else 0) + 46, y0 + 1,
                      fill=p.accent, width=2)

    def _connector(self, x_from, x_to, y):
        c, p = self.canvas, self.p
        c.create_line(x_from, y, x_to, y, fill=p.line)
        for i in range(1, 6):
            x = x_from + (x_to - x_from) * i / 6
            c.create_line(x, y - 3, x, y + 3, fill=p.line)
        c.create_oval(x_from - 3, y - 3, x_from + 3, y + 3, fill=p.accent, outline="")
        for k in range(2):
            dot = c.create_oval(0, 0, 0, 0, fill=p.accent_soft, outline="")
            self._dots.append((dot, x_from, x_to, y, k * 0.5))

    def _build_left(self, x0, y0, x1, y1, cy, radius):
        c, p, f = self.canvas, self.p, self.fonts
        self._plate(x0, y0, x1, y1, notch_left=True)
        c.create_text(x0 + 22, y0 + 18, text="SYSTEM VITALS", anchor="w",
                      fill=p.accent, font=f.l(10))
        inner_left, inner_right = x0 + 22, x1 - 20
        compact = (y1 - y0) < 150
        first = y0 + (32 if compact else 44)
        row = min(54, (y1 - y0 - (30 if compact else 40)) / 3)
        bar_offset, bar_height = (9, 5) if compact else (12, 8)
        for index, (key, label) in enumerate(self.GAUGES):
            y = first + index * row
            c.create_text(inner_left, y, text=label, anchor="w",
                          fill=p.muted, font=f.l(8 if compact else 9))
            value = c.create_text(inner_right, y, text="--", anchor="e",
                                  fill=p.text, font=f.m(10 if compact else 11))
            seg_gap = 2
            seg_w = (inner_right - inner_left - seg_gap * (GAUGE_SEGMENTS - 1)) / GAUGE_SEGMENTS
            segments = []
            for s in range(GAUGE_SEGMENTS):
                sx = inner_left + s * (seg_w + seg_gap)
                segments.append(c.create_rectangle(
                    sx, y + bar_offset, sx + seg_w, y + bar_offset + bar_height,
                    fill=p.accent_dark, outline=""))
            self._gauge_items[key] = (value, segments)
        self._connector(x1, self.canvas_center_x() - radius - 10, cy)

    def _build_right(self, x0, y0, x1, y1, cy, radius):
        c, p, f = self.canvas, self.p, self.fonts
        self._plate(x0, y0, x1, y1, notch_left=False)
        c.create_text(x0 + 22, y0 + 18, text="CORE STATUS", anchor="w",
                      fill=p.accent, font=f.l(10))
        inner_left, inner_right = x0 + 22, x1 - 20
        compact = (y1 - y0) < 150
        row = min(40, (y1 - y0 - (34 if compact else 40)) / len(self.INFO))
        for index, (key, label) in enumerate(self.INFO):
            y = y0 + (38 if compact else 46) + index * row
            c.create_text(inner_left, y, text=label, anchor="w",
                          fill=p.muted, font=f.l(9))
            self._info_items[key] = c.create_text(
                inner_right, y, text="--", anchor="e", fill=p.text, font=f.m(11))
            c.create_line(inner_left, y + 13, inner_right, y + 13, fill=p.grid)
        self._connector(x0, self.canvas_center_x() + radius + 10, cy)

    def canvas_center_x(self):
        return self._size[0] / 2

    # -- dynamic updates ---------------------------------------------------
    def _apply_caption(self):
        if self._caption_item is None:
            return
        colour = self.p.amber if self._caption_level == "warn" else self.p.accent
        self.canvas.itemconfigure(
            self._caption_item, text=self._caption_text.upper(), fill=colour)

    def _apply_gauges(self):
        c, p = self.canvas, self.p
        for key, (value_item, segments) in self._gauge_items.items():
            value = self._values.get(key)
            if value is None:
                c.itemconfigure(value_item, text="--", fill=p.muted)
                lit = 0
            else:
                c.itemconfigure(value_item, text=f"{value:3.0f}%",
                                fill=p.amber if value >= 85 else p.text)
                lit = round(clamp01(value / 100.0) * len(segments))
            colour = p.amber if (value or 0) >= 85 else p.accent
            for i, seg in enumerate(segments):
                c.itemconfigure(seg, fill=colour if i < lit else p.accent_dark)

    def _apply_info(self):
        for key, item in self._info_items.items():
            self.canvas.itemconfigure(item, text=self._info.get(key, "--"))

    def tick(self, dt):
        self.t += dt
        if self.orb:
            self.orb.tick(dt)
        speed = 0.22 + 0.9 * self._activity
        c = self.canvas
        for dot, x0, x1, y, offset in self._dots:
            frac = (self.t * speed + offset) % 1.0
            x = x0 + (x1 - x0) * frac
            c.coords(dot, x - 2.5, y - 2.5, x + 2.5, y + 2.5)
