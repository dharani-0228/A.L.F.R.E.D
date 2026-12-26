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
    """Deep navy terminal palette with electric blue/cyan and amber alerts."""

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
    "boot": dict(
        spin=2.4, scan=2.0, pulse=1.2, amp=0.08, wave=0.0,
        tighten=0.0, warm=0.0, orbit=0.25, platform=0.0, response=0.0,
    ),
    "idle": dict(
        spin=0.30, scan=0.45, pulse=0.28, amp=0.045, wave=0.0,
        tighten=0.0, warm=0.0, orbit=0.0, platform=0.0, response=0.0,
    ),
    "listening": dict(
        spin=0.55, scan=0.75, pulse=0.95, amp=0.06, wave=0.0,
        tighten=1.0, warm=0.0, orbit=0.08, platform=0.0, response=0.0,
    ),
    "thinking": dict(
        spin=2.35, scan=4.20, pulse=2.8, amp=0.09, wave=0.0,
        tighten=0.0, warm=0.0, orbit=1.0, platform=0.0, response=0.0,
    ),
    "speaking": dict(
        spin=0.85, scan=1.0, pulse=1.55, amp=0.085, wave=1.0,
        tighten=0.0, warm=0.0, orbit=0.16, platform=0.0, response=1.0,
    ),
    "alert": dict(
        spin=0.55, scan=0.8, pulse=2.2, amp=0.07, wave=0.0,
        tighten=0.0, warm=1.0, orbit=0.0, platform=0.0, response=0.55,
    ),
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
    """State-reactive blue energy sphere drawn with native Tk canvas items.

    The floating orb stays lightweight: canvas objects are created once and
    re-positioned during animation. Idle shows a quiet halo, thinking adds
    intersecting orbital rings, speaking adds expanding response rings, and
    alert blends the sphere to amber.
    """

    def __init__(self, canvas, cx, cy, radius, *, background, accent=None,
                 amber=None, compact=False, tag="orbcore", boot=False):
        self.canvas = canvas
        self.bg = background
        self.accent = accent or PALETTE.accent
        self.amber = amber or PALETTE.amber
        self.compact = compact
        self.tag = tag
        self.state = "boot" if boot else "idle"
        self.params = dict(STATE_PARAMS[self.state])
        self.target = dict(self.params)
        self.t = 0.0
        self.phase = 0.0
        self.rot_ticks = 0.0
        self.rot_arcs = 0.0
        self.rot_scan = 0.0
        self.appear = 0.0 if boot else 1.0
        self.boot_done = not boot
        self._ext_level = None
        self._bars = [0.0] * (WAVE_BARS // 2 + 1)
        self._wave_visible = None
        self.build(cx, cy, radius)

    def build(self, cx, cy, radius):
        """Create the sphere, dotted halo, orbit paths, and response rings."""
        self.canvas.delete(self.tag)
        self.cx, self.cy, self.R = cx, cy, radius
        c, R, bg, tag = self.canvas, radius, self.bg, (self.tag,)
        self._last_palette_key = None

        # A few soft halo outlines leave the rest of a transparent orb window clear.
        self._halo = [
            c.create_oval(
                cx - R * (0.98 - i * 0.045),
                cy - R * (0.98 - i * 0.045),
                cx + R * (0.98 - i * 0.045),
                cy + R * (0.98 - i * 0.045),
                outline=bg, width=1, tags=tag,
            )
            for i in range(3)
        ]

        # Fine dotted guide ring, like the idle/alert states in the reference.
        self._dots = []
        count = 28 if self.compact else 48
        for index in range(count):
            angle = math.tau * index / count
            dot = c.create_oval(0, 0, 0, 0, fill=bg, outline="", tags=tag)
            self._dots.append((angle, dot))

        # Two intersecting elliptical paths are the thinking/acting signature.
        self._orbits = [
            c.create_line(
                cx, cy, cx, cy, fill=bg, width=max(1, R * 0.025),
                smooth=True, splinesteps=24, tags=tag,
            )
            for _ in range(2)
        ]

        # Responding produces the bright concentric pulse seen in the reference.
        self._response_rings = [
            c.create_oval(
                cx, cy, cx, cy, outline=bg, width=max(1, R * 0.025), tags=tag
            )
            for _ in range(3)
        ]

        # Three persistent levitation-platform rings, like the reference video.
        self._platform = [
            c.create_oval(
                cx, cy, cx, cy, outline=bg, width=max(1, R * 0.025), tags=tag
            )
            for _ in range(3)
        ]
        mark_count = 18 if self.compact else 36
        self._platform_marks = [
            c.create_line(cx, cy, cx, cy, fill=bg, width=1, tags=tag)
            for _ in range(mark_count)
        ]

        # The core has a soft halo, a luminous glass body and a bright glint.
        self._core_glow = [
            c.create_oval(0, 0, 0, 0, outline=bg, width=1, tags=tag)
            for _ in range(3)
        ]
        self._core_ring = c.create_oval(
            0, 0, 0, 0, outline=bg, width=max(1, R * 0.025), tags=tag
        )
        self._core = [
            c.create_oval(0, 0, 0, 0, fill=bg, outline="", tags=tag)
            for _ in range(9)
        ]
        # A dotted front hemisphere gives the idle core the spherical mesh
        # shown in the reference image. The compact orb uses fewer points.
        self._surface_dots = []
        latitude_steps = 7 if self.compact else 9
        longitude_steps = 7 if self.compact else 11
        for row in range(latitude_steps):
            latitude = -0.92 + 1.84 * row / max(1, latitude_steps - 1)
            for column in range(longitude_steps):
                longitude = -1.35 + 2.70 * column / max(1, longitude_steps - 1)
                depth = math.cos(latitude) * math.cos(longitude)
                if depth <= 0:
                    continue
                sphere_radius = R * 0.60
                x = cx + sphere_radius * math.cos(latitude) * math.sin(longitude)
                y = cy + sphere_radius * math.sin(latitude)
                dot_radius = max(0.65, R * (0.008 if self.compact else 0.006))
                item = c.create_oval(
                    x - dot_radius, y - dot_radius, x + dot_radius, y + dot_radius,
                    fill=bg, outline="", tags=tag,
                )
                strength = 0.25 + 0.62 * depth
                self._surface_dots.append((item, strength))

        # Latitude / longitude meridians make the dotted globe read as a 3D orb.
        self._surface_lines = [
            c.create_line(cx, cy, cx, cy, fill=bg, width=1, smooth=True, tags=tag)
            for _ in range(5)
        ]
        self._core_glint = c.create_oval(
            0, 0, 0, 0, fill="#ffffff", outline="", tags=tag
        )

        # Full workspace can show a restrained audio waveform when speaking.
        self._wave = []
        if not self.compact:
            self._wave = [
                c.create_line(
                    cx, cy, cx, cy, fill=bg, width=2,
                    state="hidden", tags=tag,
                )
                for _ in range(WAVE_BARS)
            ]
        self._wave_visible = False
        self._place_core(1.0)

    def set_state(self, state):
        """Ease to a new activity state; accept the UI's descriptive aliases."""
        aliases = {"responding": "speaking", "acting": "thinking"}
        state = aliases.get(state, state)
        if state not in STATE_PARAMS:
            raise ValueError(f"Unknown orb state: {state!r}")
        self.state = state
        self.target = dict(STATE_PARAMS[state])

    def set_level(self, level):
        """Drive the speaking waveform from a real audio level (0..1)."""
        self._ext_level = None if level is None else clamp01(float(level))

    def delete(self):
        self.canvas.delete(self.tag)

    def tick(self, dt):
        dt = max(0.0, min(dt, 0.1))
        self.t += dt
        ease = 1 - math.exp(-dt * 5.0)
        for key, goal in self.target.items():
            self.params[key] += (goal - self.params[key]) * ease

        if not self.boot_done:
            self.appear = min(1.0, self.appear + dt / 1.8)
            if self.appear >= 1.0:
                self.boot_done = True
                if self.state == "boot":
                    self.set_state("idle")

        self.phase += dt * self.params["pulse"] * math.tau
        self.rot_ticks += dt * 9.0 * self.params["spin"]
        self.rot_arcs += dt * 42.0 * self.params["spin"]
        self.rot_scan += dt * 75.0 * self.params["scan"]
        self._render()

    def _layer(self, index):
        if self.appear >= 1.0:
            return 1.0
        return clamp01((self.appear - index * 0.12) / 0.32)

    def _ellipse_points(self, rx, ry, angle, phase, segments=48, center=None):
        """Return a rotated ellipse suitable for Tk Canvas smooth lines."""
        points = []
        ca, sa = math.cos(angle), math.sin(angle)
        cx, cy = center or (self.cx, self.cy)
        for index in range(segments + 1):
            t = math.tau * index / segments + phase
            x, y = rx * math.cos(t), ry * math.sin(t)
            points.extend((
                cx + x * ca - y * sa,
                cy + x * sa + y * ca,
            ))
        return points

    def _render(self):
        c, cx, cy, R = self.canvas, self.cx, self.cy, self.R
        p = self.params
        pulse = 0.5 + 0.5 * math.sin(self.phase)
        glow = 0.78 + 0.22 * pulse
        acc = mix(self.accent, self.amber, p["warm"])
        # Halo and dotted guide ring.
        halo_gain = self._layer(4)
        for index, item in enumerate(self._halo):
            opacity = (0.14, 0.24, 0.34)[index] * glow * halo_gain
            c.itemconfigure(item, outline=mix(self.bg, acc, opacity))
        dot_gain = self._layer(3)
        dot_radius = max(0.55, R * (0.012 if self.compact else 0.009))
        dot_color = mix(self.bg, acc, (0.34 + 0.26 * glow) * dot_gain)
        if p["warm"] > 0.5:
            dot_color = mix(self.bg, self.amber, 0.72 * dot_gain)
        for angle, item in self._dots:
            radius = R * (0.86 + 0.012 * math.sin(self.t * 1.4 + angle * 3))
            x = cx + math.cos(angle) * radius
            y = cy + math.sin(angle) * radius
            c.coords(item, x - dot_radius, y - dot_radius,
                     x + dot_radius, y + dot_radius)
            c.itemconfigure(item, fill=dot_color)

        # Orbit loops appear during listening and become prominent while thinking.
        orbit_gain = p["orbit"] * self._layer(2)
        orbit_specs = (
            (R * 0.83, R * 0.29, math.radians(-24), self.rot_arcs),
            (R * 0.76, R * 0.25, math.radians(58), -self.rot_arcs * 0.78),
        )
        for index, (rx, ry, angle, phase) in enumerate(orbit_specs):
            coords = self._ellipse_points(rx, ry, angle, phase)
            c.coords(self._orbits[index], *coords)
            alpha = orbit_gain * (0.90 if index == 0 else 0.66) * glow
            color = (
                mix(self.bg, acc, alpha) if orbit_gain > 0.015 else acc
            )
            c.itemconfigure(
                self._orbits[index],
                fill=color,
                width=max(1, R * (0.028 if index == 0 else 0.019)),
                state="normal" if orbit_gain > 0.015 else "hidden",
            )

        # Layered levitation platform remains visible in standby, brightens on
        # listening and speaking, and accelerates when ALFRED is processing.
        platform_gain = p["platform"] * self._layer(2)
        platform_specs = ((0.52, 0.075, 0.30), (0.68, 0.105, 0.325), (0.82, 0.135, 0.35))
        for index, (item, (rx_factor, ry_factor, y_factor)) in enumerate(
            zip(self._platform, platform_specs)
        ):
            rx, ry = R * rx_factor, R * ry_factor
            y = cy + R * y_factor
            c.coords(item, cx - rx, y - ry, cx + rx, y + ry)
            shimmer = 0.78 + 0.22 * math.sin(self.t * 2.4 + index * 0.8)
            c.itemconfigure(
                item,
                outline=mix(self.bg, acc, platform_gain * (0.82 - index * 0.13) * shimmer),
                width=max(1, R * (0.035 - index * 0.008)),
                state="normal" if platform_gain > 0.015 else "hidden",
            )

        for index, item in enumerate(self._platform_marks):
            angle = math.tau * index / len(self._platform_marks) + self.rot_ticks * 0.035
            rx, ry = R * 0.82, R * 0.135
            y = cy + R * 0.35
            x0 = cx + math.cos(angle) * rx
            y0 = y + math.sin(angle) * ry
            dx = math.cos(angle) * max(1.2, R * 0.018)
            dy = math.sin(angle) * max(1.0, R * 0.014)
            c.coords(item, x0 - dx, y0 - dy, x0 + dx, y0 + dy)
            blink = 0.45 + 0.55 * (0.5 + 0.5 * math.sin(self.t * 2.8 + index))
            c.itemconfigure(
                item,
                fill=(
                    mix(self.bg, acc, platform_gain * blink)
                    if platform_gain > 0.08 else ""
                ),
                width=max(1, R * 0.012),
                state="normal" if platform_gain > 0.08 else "hidden",
            )

        # Responding expands and brightens concentric rings around the sphere.
        response_gain = p["response"] * self._layer(1)
        for index, item in enumerate(self._response_rings):
            base = (0.56, 0.72, 0.88)[index]
            radius = R * (base + 0.025 * math.sin(self.phase - index * 0.6))
            c.coords(item, cx - radius, cy - radius, cx + radius, cy + radius)
            c.itemconfigure(
                item,
                outline=mix(self.bg, acc, response_gain * (0.98 - index * 0.16) * glow),
                width=max(1, R * (0.04 - index * 0.009)),
                state="normal" if response_gain > 0.015 else "hidden",
            )

        # Breathing plasma sphere, lit from within and crossed by animated
        # holographic latitude/longitude paths.
        scale = 1.0 + p["amp"] * (pulse - 0.5) * 2.0
        self._place_core(scale)
        core_ring = mix(self.bg, acc, (0.45 + 0.28 * glow) * self._layer(0))
        c.itemconfigure(
            self._core_ring, outline=core_ring,
            width=max(1, R * 0.022),
        )
        for index, item in enumerate(self._core_glow):
            glow_radius = R * (0.60 + index * 0.055) * scale
            c.coords(
                item, cx - glow_radius, cy - glow_radius,
                cx + glow_radius, cy + glow_radius,
            )
            c.itemconfigure(
                item,
                outline=mix(self.bg, acc, (0.16 - index * 0.035) * glow),
                width=max(1, R * 0.018),
            )

        for index, item in enumerate(self._core):
            fraction = index / (len(self._core) - 1)
            base = mix("#03152f", acc, min(1.0, fraction * 1.35))
            base = mix(base, "#e5faff", max(0.0, fraction - 0.44) * 1.9)
            if p["warm"] > 0.5:
                base = mix("#341a08", self.amber, min(1.0, fraction * 1.2))
                base = mix(base, "#fff6d8", max(0.0, fraction - 0.48) * 1.8)
            c.itemconfigure(item, fill=base)

        core_radius = R * 0.60 * scale
        core_cy = cy
        surface_color = mix(self.bg, acc, (0.24 + 0.10 * glow) * self._layer(0))
        surface_specs = (
            (core_radius * 0.96, core_radius * 0.25, 0.0, self.rot_arcs * 0.025),
            (core_radius * 0.83, core_radius * 0.20, math.radians(42), -self.rot_arcs * 0.018),
            (core_radius * 0.24, core_radius * 0.96, math.radians(-18), self.rot_arcs * 0.012),
            (core_radius * 0.24, core_radius * 0.96, math.radians(18), -self.rot_arcs * 0.012),
            (core_radius * 0.96, core_radius * 0.12, math.radians(-12), self.rot_arcs * 0.03),
        )
        for index, (item, spec) in enumerate(zip(self._surface_lines, surface_specs)):
            rx, ry, angle, phase = spec
            c.coords(
                item,
                *self._ellipse_points(
                    rx, ry, angle, phase, center=(cx, core_cy)
                ),
            )
            c.itemconfigure(
                item,
                fill=surface_color if p["warm"] < 0.5 else mix(self.bg, self.amber, 0.42),
                width=max(1, R * (0.008 if index < 4 else 0.012)),
                state="normal",
            )

        # Dot brightness follows the sphere's depth; a warmer state recolours
        # the mesh amber, while idle remains a calm electric-blue hologram.
        for item, strength in self._surface_dots:
            colour = mix(self.bg, acc, strength * (0.82 + 0.18 * glow))
            c.itemconfigure(item, fill=colour)

        # A small specular highlight makes the core look like a lit glass globe.
        glint_radius = max(1.2, R * 0.035)
        glint_x = cx - core_radius * 0.30
        glint_y = core_cy - core_radius * 0.34
        c.coords(
            self._core_glint,
            glint_x - glint_radius, glint_y - glint_radius,
            glint_x + glint_radius, glint_y + glint_radius,
        )
        c.itemconfigure(self._core_glint, fill="#f1fff7", state="normal")

        if self._wave:
            self._update_wave(acc=acc, gain=self._layer(0))

    def _place_core(self, scale):
        c, cx, cy, R = self.canvas, self.cx, self.cy, self.R
        # The idle sphere is centred inside its dotted halo, as in the reference.
        core_radius = R * 0.60 * scale
        core_cy = cy
        ring_radius = core_radius * 1.10
        c.coords(
            self._core_ring,
            cx - ring_radius, core_cy - ring_radius,
            cx + ring_radius, core_cy + ring_radius,
        )
        for index, item in enumerate(self._core):
            factor = 1.0 - index * 0.105
            radius = core_radius * factor
            c.coords(
                item,
                cx - radius, core_cy - radius,
                cx + radius, core_cy + radius,
            )

    def _update_wave(self, acc, gain):
        c, cx, cy, R = self.canvas, self.cx, self.cy, self.R
        strength = self.params["wave"] * gain
        if self._ext_level is not None:
            base = self._ext_level
        else:
            base = (0.45 + 0.55 * (0.5 + 0.5 * math.sin(self.t * 2.7))) * (
                0.7 + 0.3 * math.sin(self.t * 1.3 + 1.0)
            )
        half = WAVE_BARS // 2
        for index in range(half + 1):
            goal = strength * base * (
                0.35 + 0.65 * abs(math.sin(
                    self.t * 6.5 + index * 0.55
                    + 1.7 * math.sin(self.t * 1.9 + index * 0.3)
                ))
            )
            goal += strength * 0.15 * random.random()
            self._bars[index] += (goal - self._bars[index]) * 0.45
        visible = strength > 0.02 or max(self._bars) > 0.02
        if visible != self._wave_visible:
            self._wave_visible = visible
            for item in self._wave:
                c.itemconfigure(item, state="normal" if visible else "hidden")
        if not visible:
            return
        inner = R * 0.43
        reach = R * 0.20
        for index, item in enumerate(self._wave):
            level = self._bars[index if index <= half else WAVE_BARS - index]
            angle = math.tau * index / WAVE_BARS
            r_out = inner + 1.5 + level * reach
            c.coords(
                item,
                cx + inner * math.cos(angle),
                cy + inner * math.sin(angle),
                cx + r_out * math.cos(angle),
                cy + r_out * math.sin(angle),
            )
            c.itemconfigure(
                item,
                fill=mix(self.bg, mix(acc, "#ffffff", level * 0.5),
                         0.35 + 0.65 * level),
            )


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

    def __init__(
        self, canvas, fonts, palette=PALETTE, boot=False, show_side_panels=True
    ):
        self.canvas = canvas
        self.fonts = fonts
        self.p = palette
        self.orb = None
        self._boot = boot
        self.show_side_panels = bool(show_side_panels)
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

        label_zone = 32
        cx = width / 2
        cy = (height - label_zone) / 2 + 8
        radius = max(40, min((height - label_zone) / 2 - 8, 280, width * 0.38))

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
        if self.show_side_panels and plate_w >= 150:
            self._build_left(10, 8, 10 + plate_w, height - label_zone, cy, radius)
            self._build_right(width - 10 - plate_w, 8, width - 10,
                              height - label_zone, cy, radius)
        elif not self.show_side_panels:
            # Subtle signal lines connect the hero orb to the live side columns
            # without placing extra cards around the centrepiece.
            left_end = cx - radius - 10
            right_start = cx + radius + 10
            if left_end > 18:
                self._connector(8, left_end, cy)
            if width - right_start > 18:
                self._connector(right_start, width - 8, cy)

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
