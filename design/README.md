# Alfred — UI/UX design concept

Static, standalone HTML mockups of the Alfred assistant interface. These are
design references (open directly in a browser, no build step) rather than
part of the running app in `interface/web_assets/` — use them to compare
against or evolve that implementation.

## Files

- `alfred-ui-concept.html` — the main interaction flow: a compact floating
  idle orb that expands into the full workspace (system log, central orb,
  "Today" insights, voice input bar) on click. Click the Idle / Thinking /
  Responding / Alert pills at the bottom to preview how the central orb
  reacts in each state.
- `alfred-orb-states.html` — a single reference sheet showing all four orb
  states side by side with a short description of each.

## Visual language

- Palette: dark HUD background (`#070a11`) with a faint blue grid, blue
  accent (`#4fa6ff` / `#7cc4ff`) for Idle / Thinking / Responding, and amber
  (`#f5a524`) reserved for Alert.
- The central orb communicates state through core color, glow intensity,
  and the rotation speed of two concentric rings — slow and dim at Idle,
  faster at Thinking, brightest with an expanding pulse at Responding, amber
  and urgent at Alert.
- Typography: Inter for UI text, JetBrains Mono for metrics/log timestamps
  (status bar, system log).
- All animations are wrapped in a `prefers-reduced-motion` override.

## Relationship to the live app

`interface/web_assets/alfred.html` already implements a compact-orb /
expanded-panel pattern with a closely related blue palette. These mockups
are a design exploration of that same pattern — including the four explicit
orb states and the workspace layout (system log, insights, voice bar) — to
align on before carrying any of it back into the production interface.
