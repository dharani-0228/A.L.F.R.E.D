import math

import pytest

from interface import hud
from interface.hud import (
    OrbCore, HudFonts, HudStage, PALETTE, STATE_PARAMS, mix, resolve_fonts,
)


class FakeCanvas:
    """Records canvas calls so animation logic can be tested without a display."""

    def __init__(self):
        self._next = 0
        self.kinds = {}
        self.geometry = {}
        self.options = {}

    def _create(self, kind, coords, kwargs):
        self._next += 1
        self.kinds[self._next] = kind
        self.geometry[self._next] = list(coords)
        self.options[self._next] = dict(kwargs)
        return self._next

    def create_oval(self, *coords, **kwargs):
        return self._create("oval", coords, kwargs)

    def create_arc(self, *coords, **kwargs):
        return self._create("arc", coords, kwargs)

    def create_line(self, *coords, **kwargs):
        return self._create("line", coords, kwargs)

    def create_polygon(self, *coords, **kwargs):
        return self._create("polygon", coords, kwargs)

    def create_rectangle(self, *coords, **kwargs):
        return self._create("rectangle", coords, kwargs)

    def create_text(self, x, y, **kwargs):
        return self._create("text", (x, y), kwargs)

    def coords(self, item, *values):
        self.geometry[item] = list(values)

    def itemconfigure(self, item, **kwargs):
        self.options[item].update(kwargs)

    def delete(self, tag):
        """Like Tk: "all" clears everything, otherwise only items with the tag."""
        for item in list(self.kinds):
            tags = self.options[item].get("tags", ())
            tags = (tags,) if isinstance(tags, str) else tuple(tags)
            if tag == "all" or tag in tags:
                for table in (self.kinds, self.geometry, self.options):
                    del table[item]


def make_orb(compact=False, boot=False, radius=100):
    canvas = FakeCanvas()
    orb = OrbCore(canvas, 150, 150, radius, background=PALETTE.background,
                  compact=compact, boot=boot)
    return canvas, orb


def run(orb, seconds, dt=1 / 30):
    for _ in range(int(seconds / dt)):
        orb.tick(dt)


def test_mix_blends_and_clamps():
    assert mix("#000000", "#ffffff", 0) == "#000000"
    assert mix("#000000", "#ffffff", 1) == "#ffffff"
    assert mix("#000000", "#ffffff", 0.5) == "#808080"
    assert mix("#102030", "#ffffff", 5) == "#ffffff"
    assert mix("#102030", "#ffffff", -5) == "#102030"


@pytest.mark.parametrize("compact", [False, True])
def test_orb_animates_every_state_inside_its_radius(compact):
    canvas, orb = make_orb(compact=compact)
    for state in STATE_PARAMS:
        orb.set_state(state)
        run(orb, 1.0)
    for item, kind in canvas.kinds.items():
        if kind != "line":
            continue
        points = canvas.geometry[item]
        for x, y in zip(points[::2], points[1::2]):
            assert math.hypot(x - 150, y - 150) <= 100 + 0.01


def test_idle_orb_matches_dotted_blue_holographic_sphere():
    canvas, orb = make_orb(compact=True)
    run(orb, 0.5)

    assert len(orb._dots) == 28
    assert len(orb._surface_dots) >= 30
    assert all(canvas.options[item].get("state") == "hidden" for item in orb._orbits)
    assert all(canvas.options[item].get("state") == "hidden" for item in orb._platform)
    assert all(canvas.options[item].get("state") == "hidden" for item in orb._response_rings)
    assert all(canvas.options[item].get("state") == "normal" for item in orb._surface_lines)
    assert all(canvas.options[item]["fill"] != orb.bg for item, _strength in orb._surface_dots)


def test_thinking_orb_uses_two_intersecting_orbital_rings():
    canvas, orb = make_orb(compact=True)
    orb.set_state("thinking")
    run(orb, 1.0)

    assert all(canvas.options[item].get("state") == "normal" for item in orb._orbits)
    assert all(canvas.options[item].get("state") == "hidden" for item in orb._response_rings)


def test_responding_orb_uses_concentric_pulse_rings():
    canvas, orb = make_orb(compact=True)
    orb.set_state("responding")
    run(orb, 1.0)

    assert orb.state == "speaking"
    assert all(
        canvas.options[item].get("state") == "normal"
        for item in orb._response_rings
    )
    assert all(canvas.options[item].get("state") == "hidden" for item in orb._platform)


def test_alert_orb_changes_core_and_dotted_halo_to_amber():
    canvas, orb = make_orb(compact=True)
    orb.set_state("alert")
    run(orb, 1.0)

    assert orb.params["warm"] == pytest.approx(1.0, abs=0.05)
    assert canvas.options[orb._dots[0][1]]["fill"] != orb.accent
    assert canvas.options[orb._dots[0][1]]["fill"] != orb.bg


def test_orb_rejects_unknown_state():
    _canvas, orb = make_orb()
    with pytest.raises(ValueError):
        orb.set_state("dancing")


def test_orb_eases_towards_the_new_state_instead_of_jumping():
    _canvas, orb = make_orb()
    idle_scan = orb.params["scan"]
    orb.set_state("thinking")
    orb.tick(1 / 30)
    assert idle_scan < orb.params["scan"] < STATE_PARAMS["thinking"]["scan"]
    run(orb, 3.0)
    assert orb.params["scan"] == pytest.approx(STATE_PARAMS["thinking"]["scan"], abs=0.05)


def test_orb_boot_fades_in_then_settles_to_idle():
    _canvas, orb = make_orb(boot=True)
    assert orb.state == "boot" and orb.appear == 0.0
    run(orb, 2.5)
    assert orb.appear == 1.0 and orb.boot_done
    assert orb.state == "idle"


def test_waveform_only_shows_while_speaking():
    canvas, orb = make_orb()
    run(orb, 1.0)
    assert orb._wave_visible is False
    orb.set_state("speaking")
    run(orb, 1.0)
    assert orb._wave_visible is True
    assert any(canvas.options[i].get("state") == "normal" for i in orb._wave)
    orb.set_state("idle")
    run(orb, 3.0)
    assert orb._wave_visible is False


def test_external_audio_level_drives_the_waveform():
    _canvas, orb = make_orb()
    orb.set_state("speaking")
    orb.set_level(1.0)
    run(orb, 1.0)
    loud = max(orb._bars)
    orb.set_level(0.0)
    run(orb, 1.0)
    assert loud > 0.5 and max(orb._bars) < loud


def test_compact_orb_never_fills_with_the_transparency_key():
    canvas, orb = make_orb(compact=True, radius=43)
    for state in STATE_PARAMS:
        orb.set_state(state)
        run(orb, 0.5)
    fills = [o.get("fill") for o in canvas.options.values() if o.get("fill")]
    assert fills and PALETTE.background not in fills


def test_orb_rebuild_replaces_items_and_keeps_state():
    canvas, orb = make_orb()
    orb.set_state("listening")
    before = len(canvas.kinds)
    orb.build(300, 120, 60)
    assert len(canvas.kinds) == before
    assert orb.state == "listening" and orb.cx == 300 and orb.R == 60


def test_fonts_fall_back_cleanly_without_a_display():
    fonts = resolve_fonts(None)
    assert isinstance(fonts, HudFonts)
    for role in (fonts.d(12), fonts.b(12), fonts.l(9), fonts.m(10)):
        assert isinstance(role[0], str) and role[1] in (9, 10, 12)
    assert fonts.l(9)[2] == "bold"
    assert fonts.d(14, True)[2] == "bold"


def test_private_font_registration_is_windows_only(monkeypatch):
    monkeypatch.setattr(hud.sys, "platform", "linux")
    assert hud.register_private_fonts() == set()


def test_bundled_fonts_and_licences_are_present():
    names = {p.name for p in hud.FONT_DIR.iterdir()}
    for font in ("Rajdhani-Medium.ttf", "Rajdhani-Bold.ttf",
                 "Orbitron-Variable.ttf", "ShareTechMono-Regular.ttf"):
        assert font in names
    assert {"OFL-Rajdhani.txt", "OFL-Orbitron.txt", "OFL-ShareTechMono.txt"} <= names


def make_stage(width=1000, height=236):
    canvas = FakeCanvas()
    stage = HudStage(canvas, resolve_fonts(None))
    stage.relayout(width, height)
    return canvas, stage


def test_stage_builds_gauges_info_and_orb():
    _canvas, stage = make_stage()
    assert set(stage._gauge_items) == {"cpu", "ram", "disk"}
    assert set(stage._info_items) == {"engine", "route", "memory", "uptime"}
    assert stage.orb is not None and stage.orb.R <= 220


def test_workspace_stage_gives_the_energy_orb_room_to_dominate():
    _canvas, stage = make_stage(1000, 360)
    assert stage.orb is not None
    assert stage.orb.R == pytest.approx(156)


def test_navy_blue_palette_matches_the_reference_dashboard():
    assert PALETTE.background == "#050a12"
    assert PALETTE.accent == "#3de6ff"
    assert PALETTE.accent_soft == "#8df3ff"


def test_stage_can_hide_internal_panels_for_a_clean_centrepiece():
    canvas = FakeCanvas()
    stage = HudStage(canvas, resolve_fonts(None), show_side_panels=False)
    stage.relayout(1200, 480)

    assert stage.orb is not None
    assert stage.orb.R > 200
    assert not stage._gauge_items
    assert not stage._info_items
    assert stage._dots  # thin data-link connectors remain around the hero orb


def test_full_workspace_stage_uses_a_large_hero_orb():
    canvas = FakeCanvas()
    stage = HudStage(canvas, resolve_fonts(None), show_side_panels=False)
    stage.relayout(1200, 760)

    assert stage.orb is not None
    assert stage.orb.R == pytest.approx(280)
    assert not stage._gauge_items
    assert not stage._info_items
    assert stage._dots


def test_stage_ignores_tiny_sizes():
    canvas = FakeCanvas()
    stage = HudStage(canvas, resolve_fonts(None))
    stage.relayout(88, 88)
    assert stage.orb is None and not canvas.kinds


def test_gauges_light_segments_in_proportion_and_warn_when_high():
    canvas, stage = make_stage()
    stage.set_metrics(cpu=50, ram=None, disk=95)
    _value, segments = stage._gauge_items["cpu"]
    lit = [canvas.options[s]["fill"] for s in segments if canvas.options[s]["fill"] == PALETTE.accent]
    assert len(lit) == 11
    disk_value, disk_segments = stage._gauge_items["disk"]
    assert canvas.options[disk_value]["fill"] == PALETTE.amber
    assert canvas.options[disk_segments[0]]["fill"] == PALETTE.amber
    ram_value, _ = stage._gauge_items["ram"]
    assert canvas.options[ram_value]["text"] == "--"


def test_stage_info_caption_and_state_forwarding():
    canvas, stage = make_stage()
    stage.set_info(engine="CLOUD", route="local", bogus="ignored")
    assert canvas.options[stage._info_items["engine"]]["text"] == "CLOUD"
    assert canvas.options[stage._info_items["route"]]["text"] == "local"
    stage.set_caption("Attention", "warn")
    assert canvas.options[stage._caption_item]["text"] == "ATTENTION"
    assert canvas.options[stage._caption_item]["fill"] == PALETTE.amber
    stage.set_state("thinking")
    assert stage.orb.state == "thinking" and stage._activity == 1.0
    stage.tick(1 / 30)


def test_stage_relayout_survives_resizes():
    canvas, stage = make_stage(1000, 236)
    stage.relayout(850, 150)
    stage.relayout(1400, 236)
    assert stage.orb.cx == 700
