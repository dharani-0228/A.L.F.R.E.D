// ALFRED reactive dashboard controller. All visible activity is supplied by
// the Python runtime; the orb is driven by real request and voice states.

let busy = false;
let lastStatus = null;
let lastMessageId = 0;
let lastActivityId = 0;
let responseReset = null;
let alertHold = false;
let windowScale = 1.0;
const CIRCUMFERENCE = 2 * Math.PI * 24;

const STATE_COPY = {
  idle: ["01 — IDLE", "Calm blue sphere, slow pulse and dotted holographic halo."],
  listening: ["LISTENING", "Microphone active. Waiting for your verified voice or input."],
  thinking: ["02 — THINKING", "Intersecting orbital rings rotate faster around the sphere."],
  responding: ["03 — RESPONDING", "Expanding concentric rings, brighter core and energy pulse."],
  acting: ["ACTING", "Executing a requested desktop or system action."],
  alert: ["04 — ALERT", "Amber core and warning-coloured rings."]
};

function tickClock() {
  const now = new Date();
  document.getElementById("clock").textContent =
    now.toLocaleTimeString([], { hour12: false });
  document.getElementById("date").textContent =
    now.toLocaleDateString([], { weekday: "short", day: "2-digit", month: "short", year: "numeric" }).toUpperCase();
}
tickClock();
setInterval(tickClock, 1000);


const ORB_STATE_PARAMS = {
  boot:      { spin: 2.4, pulse: 1.2, amp: 0.08, orbit: 0.25, platform: 0, response: 0, warm: 0 },
  idle:      { spin: 0.3, pulse: 0.28, amp: 0.045, orbit: 0, platform: 0, response: 0, warm: 0 },
  listening: { spin: 0.55, pulse: 0.95, amp: 0.06, orbit: 0.08, platform: 0, response: 0, warm: 0 },
  thinking:  { spin: 2.35, pulse: 2.8, amp: 0.09, orbit: 1, platform: 0, response: 0, warm: 0 },
  speaking:  { spin: 0.85, pulse: 1.55, amp: 0.085, orbit: 0.16, platform: 0, response: 1, warm: 0 },
  alert:     { spin: 0.55, pulse: 2.2, amp: 0.07, orbit: 0, platform: 0, response: 0.55, warm: 1 }
};

function blendHex(first, second, amount) {
  const a = first.replace("#", "");
  const b = second.replace("#", "");
  const t = Math.max(0, Math.min(1, amount));
  const parts = [0, 2, 4].map((index) =>
    Math.round(
      parseInt(a.slice(index, index + 2), 16) * (1 - t) +
      parseInt(b.slice(index, index + 2), 16) * t
    )
  );
  return "#" + parts.map((value) => value.toString(16).padStart(2, "0")).join("");
}

class OrbCoreRenderer {
  constructor(canvas) {
    this.canvas = canvas;
    this.context = canvas.getContext("2d", { alpha: true });
    this.state = "idle";
    this.params = { ...ORB_STATE_PARAMS.idle };
    this.target = { ...ORB_STATE_PARAMS.idle };
    this.t = 0;
    this.phase = 0;
    this.rotation = 0;
    this.lastTime = 0;
    this.lastFrameTime = 0;
    this.width = 88;
    this.height = 88;
    this.voiceEnabled = false;
    this.voiceState = "off";
    this.resizeObserver = typeof ResizeObserver !== "undefined"
      ? new ResizeObserver(() => this.resize())
      : null;
    if (this.resizeObserver) this.resizeObserver.observe(canvas);
    window.addEventListener("resize", () => this.resize());
    this.resize();
    requestAnimationFrame((time) => this.tick(time));
  }

  resize() {
    const rect = this.canvas.getBoundingClientRect();
    const dpr = Math.max(1, Math.min(2, window.devicePixelRatio || 1));
    this.width = Math.max(1, rect.width || 88);
    this.height = Math.max(1, rect.height || 88);
    const pixelWidth = Math.round(this.width * dpr);
    const pixelHeight = Math.round(this.height * dpr);
    if (this.canvas.width !== pixelWidth || this.canvas.height !== pixelHeight) {
      this.canvas.width = pixelWidth;
      this.canvas.height = pixelHeight;
    }
    this.context.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  setState(state) {
    const mapped = state === "responding" ? "speaking" :
      state === "acting" ? "thinking" : state;
    const selected = Object.prototype.hasOwnProperty.call(ORB_STATE_PARAMS, mapped)
      ? mapped : "idle";
    this.state = selected;
    this.target = { ...ORB_STATE_PARAMS[selected] };
  }

  setVoiceState(enabled, state) {
    this.voiceEnabled = Boolean(enabled);
    this.voiceState = state || "off";
  }

  tick(timestamp) {
    // Native OrbCore runs at roughly 30 frames per second.
    if (this.lastFrameTime && timestamp - this.lastFrameTime < 30) {
      requestAnimationFrame((time) => this.tick(time));
      return;
    }
    this.lastFrameTime = timestamp;
    const dt = this.lastTime
      ? Math.min(0.1, Math.max(0, (timestamp - this.lastTime) / 1000))
      : 1 / 30;
    this.lastTime = timestamp;
    this.t += dt;
    const easing = 1 - Math.exp(-dt * 5);
    Object.keys(this.params).forEach((key) => {
      this.params[key] += (this.target[key] - this.params[key]) * easing;
    });
    this.phase += dt * this.params.pulse * Math.PI * 2;
    this.rotation += dt * 42 * this.params.spin;
    this.draw();
    requestAnimationFrame((time) => this.tick(time));
  }

  drawEllipse(ctx, cx, cy, rx, ry, rotation, color, width, phase = 0) {
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(rotation);
    ctx.beginPath();
    ctx.ellipse(0, 0, rx, ry, 0, phase, phase + Math.PI * 2);
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.stroke();
    ctx.restore();
  }

  draw() {
    const ctx = this.context;
    const width = this.width;
    const height = this.height;
    const cx = width / 2;
    const cy = height / 2;
    const radius = Math.max(8, Math.min(width, height) * 0.48);
    const p = this.params;
    const pulse = 0.5 + 0.5 * Math.sin(this.phase);
    const glow = 0.78 + 0.22 * pulse;
    const accent = blendHex("#3de6ff", "#ffb02e", p.warm);
    const orbitRotation = this.rotation * Math.PI / 180;

    ctx.clearRect(0, 0, width, height);
    ctx.save();
    ctx.lineCap = "round";
    ctx.lineJoin = "round";

    // Quiet circular halo and dotted guide ring.
    const aura = ctx.createRadialGradient(cx, cy, radius * 0.12, cx, cy, radius);
    aura.addColorStop(0, "rgba(37, 159, 255, 0.20)");
    aura.addColorStop(0.68, "rgba(20, 120, 62, 0.10)");
    aura.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = aura;
    ctx.beginPath();
    ctx.arc(cx, cy, radius, 0, Math.PI * 2);
    ctx.fill();

    ctx.setLineDash([1.2, Math.max(2.4, radius * 0.09)]);
    ctx.strokeStyle = blendHex("#050a12", accent, 0.48 * glow);
    ctx.lineWidth = Math.max(0.8, radius * 0.018);
    ctx.beginPath();
    ctx.arc(cx, cy, radius * 0.86, 0, Math.PI * 2);
    ctx.stroke();
    ctx.setLineDash([]);

    // A few fine halo circles fade up during response and alerts.
    for (let i = 0; i < 2; i += 1) {
      ctx.strokeStyle = blendHex(
        "#050a12", accent,
        p.response * (0.20 - i * 0.07) * glow
      );
      ctx.lineWidth = Math.max(0.8, radius * 0.014);
      ctx.beginPath();
      ctx.arc(cx, cy, radius * (0.96 - i * 0.045), 0, Math.PI * 2);
      ctx.stroke();
    }

    // Layered levitation platform remains visible in standby and brightens
    // during listening / speech. Small rotating marks give it a reactor deck.
    if (p.platform > 0.015) {
      const platformSpecs = [
        [0.52, 0.075, 0.30],
        [0.68, 0.105, 0.325],
        [0.82, 0.135, 0.35]
      ];
      platformSpecs.forEach(([rx, ry, yOffset], index) => {
        const shimmer = 0.78 + 0.22 * Math.sin(this.t * 2.4 + index * 0.8);
        ctx.globalAlpha = p.platform * (0.9 - index * 0.14) * shimmer;
        this.drawEllipse(
          ctx, cx, cy + radius * yOffset,
          radius * rx, radius * ry, 0, accent,
          Math.max(1, radius * (0.035 - index * 0.008))
        );
      });
      ctx.globalAlpha = p.platform;
      const markCount = this.width < 130 ? 18 : 36;
      for (let index = 0; index < markCount; index += 1) {
        const angle = Math.PI * 2 * index / markCount + this.rotation * 0.0008;
        const px = cx + Math.cos(angle) * radius * 0.82;
        const py = cy + radius * 0.35 + Math.sin(angle) * radius * 0.135;
        const dx = Math.cos(angle) * Math.max(1.2, radius * 0.018);
        const dy = Math.sin(angle) * Math.max(1, radius * 0.014);
        ctx.strokeStyle = blendHex("#050a12", accent, p.platform * (0.45 + 0.55 * pulse));
        ctx.lineWidth = Math.max(1, radius * 0.012);
        ctx.beginPath();
        ctx.moveTo(px - dx, py - dy);
        ctx.lineTo(px + dx, py + dy);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
    }

    // Intersecting elliptical energy paths rotate around the orb while thinking.
    if (p.orbit > 0.015) {
      ctx.shadowColor = accent;
      ctx.shadowBlur = radius * 0.08;
      this.drawEllipse(
        ctx, cx, cy, radius * 0.83, radius * 0.29,
        -24 * Math.PI / 180 + orbitRotation,
        blendHex("#050a12", accent, p.orbit * 0.92 * glow),
        Math.max(1, radius * 0.028)
      );
      this.drawEllipse(
        ctx, cx, cy, radius * 0.76, radius * 0.25,
        58 * Math.PI / 180 - orbitRotation * 0.78,
        blendHex("#050a12", accent, p.orbit * 0.68 * glow),
        Math.max(1, radius * 0.019)
      );
      ctx.shadowBlur = 0;
    }

    // Concentric response rings brighten and breathe as ALFRED answers.
    if (p.response > 0.015) {
      ctx.shadowColor = accent;
      ctx.shadowBlur = radius * 0.10;
      [0.56, 0.72, 0.88].forEach((base, index) => {
        const r = radius * (base + 0.025 * Math.sin(this.phase - index * 0.6));
        ctx.globalAlpha = p.response * (0.98 - index * 0.16) * glow;
        ctx.strokeStyle = accent;
        ctx.lineWidth = Math.max(1, radius * (0.04 - index * 0.009));
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, Math.PI * 2);
        ctx.stroke();
      });
      ctx.globalAlpha = 1;
      ctx.shadowBlur = 0;
    }

    // Blue holographic sphere centred inside the dotted outer halo.
    const coreRadius = radius * 0.60 * (1 + p.amp * (pulse - 0.5) * 2);
    const coreCy = cy;
    ctx.save();
    ctx.shadowColor = accent;
    ctx.shadowBlur = radius * 0.30 * glow;
    const core = ctx.createRadialGradient(
      cx - coreRadius * 0.34,
      coreCy - coreRadius * 0.38,
      coreRadius * 0.04,
      cx,
      coreCy,
      coreRadius * 1.08
    );
    if (p.warm > 0.5) {
      core.addColorStop(0, "#fff9df");
      core.addColorStop(0.22, "#ffe6a1");
      core.addColorStop(0.53, "#ffc14b");
      core.addColorStop(0.86, "#b86a19");
      core.addColorStop(1, "#381b08");
    } else {
      core.addColorStop(0, "#ffffff");
      core.addColorStop(0.16, "#d7faff");
      core.addColorStop(0.34, "#8be7ff");
      core.addColorStop(0.60, "#258eff");
      core.addColorStop(0.86, "#0756b7");
      core.addColorStop(1, "#03152f");
    }
    ctx.fillStyle = core;
    ctx.beginPath();
    ctx.arc(cx, coreCy, coreRadius, 0, Math.PI * 2);
    ctx.fill();

    // A dotted latitude/longitude mesh produces the spherical idle structure.
    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, coreCy, coreRadius * 0.99, 0, Math.PI * 2);
    ctx.clip();
    const latitudeSteps = width < 130 ? 7 : 9;
    const longitudeSteps = width < 130 ? 7 : 11;
    const dotRadius = Math.max(0.65, radius * (width < 130 ? 0.016 : 0.009));
    for (let row = 0; row < latitudeSteps; row += 1) {
      const latitude = -0.92 + 1.84 * row / Math.max(1, latitudeSteps - 1);
      for (let column = 0; column < longitudeSteps; column += 1) {
        const longitude = -1.35 + 2.70 * column / Math.max(1, longitudeSteps - 1);
        const depth = Math.cos(latitude) * Math.cos(longitude);
        if (depth <= 0) continue;
        const x = cx + coreRadius * Math.cos(latitude) * Math.sin(longitude);
        const y = coreCy + coreRadius * Math.sin(latitude);
        ctx.globalAlpha = 0.24 + 0.66 * depth;
        ctx.fillStyle = p.warm > 0.5 ? "#ffe2a0" : "#b9f3ff";
        ctx.beginPath();
        ctx.arc(x, y, dotRadius, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    ctx.globalAlpha = 1;
    this.drawEllipse(ctx, cx, coreCy, coreRadius * 0.96, coreRadius * 0.25,
      0, "rgba(215, 250, 255, .34)", Math.max(0.8, radius * 0.010), this.rotation * 0.001);
    this.drawEllipse(ctx, cx, coreCy, coreRadius * 0.83, coreRadius * 0.20,
      0.72, "rgba(105, 210, 255, .28)", Math.max(0.8, radius * 0.009), -this.rotation * 0.0007);
    this.drawEllipse(ctx, cx, coreCy, coreRadius * 0.24, coreRadius * 0.96,
      -0.31, "rgba(205, 245, 255, .22)", Math.max(0.8, radius * 0.009), this.rotation * 0.0005);
    ctx.restore();
    ctx.restore();

    // Small white-blue specular highlight.
    ctx.globalAlpha = 0.88;
    ctx.fillStyle = "#ffffff";
    ctx.shadowColor = "#b9f3ff";
    ctx.shadowBlur = radius * 0.10;
    ctx.beginPath();
    ctx.arc(
      cx - coreRadius * 0.34,
      coreCy - coreRadius * 0.38,
      Math.max(1, radius * 0.045),
      0,
      Math.PI * 2
    );
    ctx.fill();
    ctx.globalAlpha = 1;
    ctx.shadowBlur = 0;

    // The native app overlays a small microphone glyph only when voice is enabled.
    if (this.voiceEnabled) {
      const size = Math.max(15, radius * 0.52);
      const bx = cx + radius * 0.70;
      const by = cy - radius * 0.68;
      const micColor = this.voiceState === "processing"
        ? "#ffb02e"
        : this.voiceState === "speaking" ? "#b9f3ff" : "#3de6ff";
      ctx.save();
      ctx.shadowColor = micColor;
      ctx.shadowBlur = 5;
      ctx.fillStyle = "#061521";
      ctx.strokeStyle = micColor;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.arc(bx, by, size * 0.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.shadowBlur = 0;
      ctx.strokeStyle = micColor;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.roundRect(bx - size * 0.12, by - size * 0.31, size * 0.24, size * 0.47, size * 0.12);
      ctx.fillStyle = micColor;
      ctx.fill();
      ctx.beginPath();
      ctx.arc(bx, by + size * 0.07, size * 0.25, Math.PI * 0.12, Math.PI * 0.88);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(bx, by + size * 0.32);
      ctx.lineTo(bx, by + size * 0.42);
      ctx.moveTo(bx - size * 0.14, by + size * 0.42);
      ctx.lineTo(bx + size * 0.14, by + size * 0.42);
      ctx.stroke();
      ctx.restore();
    }

    ctx.restore();
  }
}

const orbCanvas = document.getElementById("orb-canvas");
const orbRenderer = orbCanvas ? new OrbCoreRenderer(orbCanvas) : null;

function setCoreState(state) {
  const allowed = Object.prototype.hasOwnProperty.call(STATE_COPY, state);
  const selected = allowed ? state : "idle";
  alertHold = selected === "alert";
  const wrap = document.getElementById("orb-wrap");
  wrap.className = selected;
  wrap.setAttribute("aria-label", "ALFRED energy orb, " + selected);
  if (orbRenderer) orbRenderer.setState(selected);
  document.getElementById("orb-label").textContent = STATE_COPY[selected][0];
  document.getElementById("orb-description").textContent = STATE_COPY[selected][1];
  document.querySelectorAll(".state-step").forEach((step) => {
    step.classList.toggle("active", step.dataset.state === selected);
  });
  document.getElementById("status-bar").textContent =
    selected === "idle" ? "LOCAL + CLOUD ROUTING" : selected.toUpperCase();
}

const messageHistory = [];

function appendMessage(who, message, role) {
  // Keep bounded session history, but do not render a transcript card below
  // the hero orb. The slim readout carries the latest command or reply.
  messageHistory.push({
    who: String(who || "SYSTEM"),
    message: String(message || ""),
    role: String(role || "system"),
    timestamp: Date.now()
  });
  if (messageHistory.length > 80) messageHistory.shift();

  const readout = document.getElementById("hero-readout");
  if (!readout) return;
  const clean = String(message || "").replace(/\\s+/g, " ").trim();
  const prefix = String(who || "SYSTEM").toUpperCase();
  const limit = 100;
  const clipped = clean.length > limit
    ? clean.slice(0, limit - 1).trimEnd() + "…"
    : clean;
  readout.textContent = prefix + "  //  " + clipped;
  readout.title = clean;
  readout.dataset.role = role || "system";
}

function addLog(item) {
  const host = document.getElementById("event-log");
  const row = document.createElement("div");
  row.className = "log-row " + (item.level || "info");
  const time = document.createElement("span");
  time.className = "log-time";
  time.textContent = item.time || "--:--:--";
  const copy = document.createElement("span");
  copy.className = "log-copy";
  const label = document.createElement("strong");
  label.textContent = item.label || "SYSTEM";
  const detail = document.createTextNode(" · " + (item.detail || ""));
  copy.appendChild(label);
  copy.appendChild(detail);
  row.appendChild(time);
  row.appendChild(copy);
  host.appendChild(row);
  while (host.children.length > 24) host.removeChild(host.firstChild);
  host.scrollTop = host.scrollHeight;
}

function updateRecentActivity(items) {
  const host = document.getElementById("recent-activity");
  host.replaceChildren();
  const visible = (items || []).slice(-7).reverse();
  if (!visible.length) {
    const empty = document.createElement("div");
    empty.className = "activity-item";
    empty.textContent = "No activity yet";
    host.appendChild(empty);
    return;
  }
  visible.forEach((item) => {
    const row = document.createElement("div");
    row.className = "activity-item";
    const time = document.createElement("span");
    time.className = "activity-time";
    time.textContent = item.time || "--:--";
    const text = document.createElement("span");
    text.className = "activity-text";
    const label = document.createElement("b");
    label.textContent = item.label || "SYSTEM";
    text.appendChild(label);
    text.appendChild(document.createTextNode(" · " + (item.detail || "")));
    row.appendChild(time);
    row.appendChild(text);
    host.appendChild(row);
  });
}

function setBusy(value) {
  busy = value;
  document.getElementById("send-btn").disabled = value;
  document.getElementById("input").disabled = false;
  if (value) {
    document.getElementById("status-bar").textContent = "PROCESSING REQUEST";
  }
}

function isCommand(text) {
  return /^(?:(?:hey\s+)?alfred[,\s]+)?(?:mode\s+(?:auto|local|cloud)|voice\s+(?:on|off)|start voice|stop voice|help|commands|list apps|list applications|installed apps|list windows|understand screen|read screen|find\s+|search\s+|open\b|launch\b|start\b|close\b|quit\b|shut down\b|memories\b|remember\b|forget:|memory history|exit$)/i.test(text.trim());
}

async function sendMessage() {
  if (busy) return;
  const input = document.getElementById("input");
  const message = input.value.trim();
  if (!message) return;
  input.value = "";
  setBusy(true);
  setCoreState(isCommand(message) ? "acting" : "thinking");
  try {
    const result = await window.pywebview.api.send_message(message);
    await refreshRuntime();
    if (result.kind === "mode") {
      applyMode(result.mode);
      setCoreState("responding");
      resetAfterResponse();
    } else if (result.kind === "exit") {
      appendMessage("SYSTEM", result.text || "ALFRED is shutting down.", "system");
      await window.pywebview.api.close_window();
      return;
    } else if (result.kind === "error") {
      setCoreState("alert");
      document.getElementById("status-bar").textContent = "ATTENTION REQUIRED";
    } else {
      setCoreState("responding");
      resetAfterResponse();
    }
    if (result.route) updateRoute(result.route);
  } catch (error) {
    appendMessage("SYSTEM", "Interface error: " + String(error), "system");
    setCoreState("alert");
  } finally {
    setBusy(false);
    await refreshRuntime();
    input.focus();
  }
}

function resetAfterResponse() {
  if (responseReset) clearTimeout(responseReset);
  responseReset = setTimeout(() => {
    if (busy) return;
    if (lastStatus && lastStatus.voice_enabled) {
      applyVoiceState(lastStatus.voice_state);
    } else {
      setCoreState("idle");
    }
  }, 4200);
}

function applyMode(mode) {
  if (!mode) return;
  document.querySelectorAll(".mode-btn").forEach((button) => {
    button.classList.toggle("active", button.dataset.mode === mode);
  });
  document.getElementById("service-mode").textContent = mode.toUpperCase();
}

async function setWindowMode(mode) {
  const selected = mode === "orb" ? "orb" : "workspace";
  document.body.classList.toggle("orb-only", selected === "orb");
  document.body.classList.toggle("workspace-mode", selected === "workspace");
  try {
    const result = await window.pywebview.api.set_window_mode(selected);
    if (result.kind === "error") {
      appendMessage("SYSTEM", result.text, "system");
      setCoreState("alert");
      return;
    }
    windowScale = Number(result.scale || 1);
    updateWindowScaleLabel();
    if (selected === "workspace") {
      const input = document.getElementById("input");
      if (input) input.focus();
    }
  } catch (error) {
    appendMessage("SYSTEM", "Could not change window view: " + String(error), "system");
    setCoreState("alert");
  }
}

function updateWindowScaleLabel() {
  const label = document.getElementById("window-scale-label");
  if (label) label.textContent = Math.round(windowScale * 100) + "%";
}

async function adjustWindowScale(delta) {
  const next = Math.max(0.75, Math.min(1.10, Math.round((windowScale + delta) * 100) / 100));
  if (next === windowScale) return;
  try {
    const result = await window.pywebview.api.set_window_scale(next);
    if (result.kind === "error") {
      appendMessage("SYSTEM", result.text, "system");
      return;
    }
    windowScale = Number(result.scale || next);
    updateWindowScaleLabel();
  } catch (error) {
    appendMessage("SYSTEM", "Could not resize workspace: " + String(error), "system");
  }
}

async function fitWorkspace() {
  windowScale = 1.0;
  updateWindowScaleLabel();
  await setWindowMode("workspace");
}

async function closeAlfred() {
  try {
    await window.pywebview.api.close_window();
  } catch (error) {
    appendMessage("SYSTEM", "Could not close ALFRED: " + String(error), "system");
  }
}

async function selectMode(mode) {
  if (busy) return;
  try {
    const result = await window.pywebview.api.set_mode(mode);
    if (result.kind === "mode") {
      applyMode(result.mode);
      appendMessage("SYSTEM", result.text, "system");
      await refreshRuntime();
    } else {
      appendMessage("SYSTEM", result.text, "system");
      setCoreState("alert");
    }
  } catch (error) {
    appendMessage("SYSTEM", "Mode change failed: " + String(error), "system");
    setCoreState("alert");
  }
}

function updateRoute(route) {
  const label = String(route || "awaiting").toUpperCase();
  document.getElementById("service-route").textContent = label;
  document.getElementById("route-value").textContent = label;
  document.getElementById("route-caption").textContent =
    label === "LOCAL" ? "Processed on this computer" :
    label === "CLOUD" ? "Routed to the cloud engine" :
    label === "COMMAND" ? "Handled by ALFRED's command system" :
    label === "PRIVACY" ? "Kept local for privacy" :
    label === "CONTROL" ? "Interface control action" :
    label === "ERROR" ? "Request failed" : "No request has been routed yet";
}

function formatUptime(seconds) {
  const total = Math.max(0, Number(seconds) || 0);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = Math.floor(total % 60);
  return hours
    ? String(hours).padStart(2, "0") + ":" + String(minutes).padStart(2, "0") + ":" + String(secs).padStart(2, "0")
    : String(minutes).padStart(2, "0") + ":" + String(secs).padStart(2, "0");
}

function applyVoiceState(state) {
  const enabled = Boolean(lastStatus && lastStatus.voice_enabled);
  const preparing = enabled && state === "preparing";
  const active = enabled && !preparing;
  const fault = Boolean(lastStatus && lastStatus.voice_error);
  const label = preparing ? "MIC PREP" : active ? "MIC ON" : "MIC OFF";
  const button = document.getElementById("voice-btn");
  const compactButton = document.getElementById("compact-mic-btn");

  [button, compactButton].forEach((control) => {
    if (!control) return;
    control.classList.toggle("active", active);
    control.classList.toggle("error", fault);
    control.title = fault
      ? "Voice setup issue. Run python voice_test.py --prepare-offline, then restart voice mode."
      : active
        ? "Microphone active with local speaker verification. Click to stop."
        : "Microphone off. Click to start speaker-verified voice mode.";
  });
  if (orbRenderer) {
    orbRenderer.setVoiceState(enabled, state);
  }
  const textLabel = document.getElementById("voice-label");
  if (textLabel) textLabel.textContent = label;
  document.getElementById("service-voice").textContent =
    active ? String(state || "listening").toUpperCase() :
      preparing ? "PREPARING" : fault ? "SETUP REQUIRED" : "OFFLINE";

  if (active && !busy && !alertHold) {
    const mapped = state === "listening" ? "listening" :
      state === "speaking" ? "responding" :
      state === "processing" ? "thinking" : "idle";
    setCoreState(mapped);
  }
  if (fault) {
    document.getElementById("status-bar").textContent = "VOICE SETUP · SEE SYSTEM LOG";
    if (!busy) setCoreState("alert");
  }
}

async function refreshRuntime() {
  try {
    const status = await window.pywebview.api.get_runtime_status();
    lastStatus = status;
    applyMode(status.mode);
    document.getElementById("activity-count").textContent =
      String(status.activity_count || 0);
    document.getElementById("service-mode").textContent =
      String(status.mode || "auto").toUpperCase();
    document.getElementById("service-uptime").textContent =
      formatUptime(status.uptime_seconds);
    updateRoute(status.last_route);
    document.getElementById("log-count").textContent =
      (status.recent_activity || []).length + " EVENTS";
    (status.messages || []).forEach((message) => {
      if (message.id > lastMessageId) {
        appendMessage(message.who, message.text, message.role);
        lastMessageId = message.id;
      }
    });
    (status.recent_activity || []).forEach((item) => {
      if (item.id > lastActivityId) {
        addLog(item);
        lastActivityId = item.id;
      }
    });
    updateRecentActivity(status.recent_activity || []);
    applyVoiceState(status.voice_state);
    document.getElementById("connection-status").textContent = "ONLINE";
    if (status.shutdown_requested && !busy) {
      await window.pywebview.api.close_window();
    }
  } catch (error) {
    document.getElementById("connection-status").textContent = "LINK LOST";
    document.getElementById("status-bar").textContent = "BACKEND CONNECTION LOST";
  }
}

function setGauge(id, percent) {
  const circle = document.getElementById(id);
  const svg = circle.closest("svg");
  const value = Math.max(0, Math.min(100, Number(percent) || 0));
  circle.style.strokeDashoffset = CIRCUMFERENCE * (1 - value / 100);
  circle.style.stroke = value >= 90 ? "#ffc75e" : "#55d9ff";
  svg.querySelector("text").textContent = Math.round(value) + "%";
}

async function refreshSystemHealth() {
  try {
    const stats = await window.pywebview.api.get_system_health();
    if (stats.error) {
      document.getElementById("health-status").textContent = stats.error;
      return;
    }
    setGauge("gauge-cpu", stats.cpu_percent);
    setGauge("gauge-ram", stats.memory_percent);
    setGauge("gauge-disk", stats.disk_percent);
    document.getElementById("health-status").textContent = "LIVE · REFRESHED EVERY 2 SECONDS";
  } catch (error) {
    document.getElementById("health-status").textContent = "SYSTEM TELEMETRY UNAVAILABLE";
  }
}

async function toggleVoice() {
  const button = document.getElementById("voice-btn");
  const compactButton = document.getElementById("compact-mic-btn");
  if (button) button.disabled = true;
  if (compactButton) compactButton.disabled = true;
  try {
    const enabled = Boolean(lastStatus && lastStatus.voice_enabled);
    const result = enabled
      ? await window.pywebview.api.stop_voice()
      : await window.pywebview.api.start_voice();
    if (result && result.kind === "error") {
      appendMessage("VOICE", result.text, "system");
      setCoreState("alert");
    } else {
      document.getElementById("status-bar").textContent =
        enabled ? "VOICE LISTENER STOPPED" : "PREPARING VOICE LISTENER";
      setCoreState(enabled ? "idle" : "thinking");
    }
    await refreshRuntime();
  } catch (error) {
    appendMessage("VOICE", "Voice control failed: " + String(error), "system");
    setCoreState("alert");
  } finally {
    if (button) button.disabled = false;
    if (compactButton) compactButton.disabled = false;
  }
}

// In compact mode the orb itself is the only control: click/tap it to open the workspace.
const orbSurface = document.getElementById("orb-wrap");
if (orbSurface) {
  const openWorkspaceFromOrb = () => {
    if (document.body.classList.contains("orb-only")) {
      setWindowMode("workspace");
    }
  };
  orbSurface.addEventListener("click", openWorkspaceFromOrb);
  orbSurface.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      openWorkspaceFromOrb();
    }
  });
}

document.getElementById("input").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    sendMessage();
  }
});
document.getElementById("input").addEventListener("input", (event) => {
  if (busy) return;
  setCoreState(event.target.value.trim() ? "listening" : "idle");
});
document.getElementById("input").addEventListener("blur", () => {
  if (!busy && !(lastStatus && lastStatus.voice_enabled)) setCoreState("idle");
});

window.addEventListener("pywebviewready", async () => {
  setCoreState("idle");
  await refreshRuntime();
  await refreshSystemHealth();
  setInterval(refreshRuntime, 850);
  setInterval(refreshSystemHealth, 2000);
  updateWindowScaleLabel();
  if (document.body.classList.contains("workspace-mode")) {
    document.getElementById("input").focus();
  }

  // Match ALFRED's hands-free desktop behaviour: verify the enrolled speaker
  // locally before accepting commands. The microphone indicator follows reality.
  const voiceResult = await window.pywebview.api.start_voice();
  if (voiceResult && voiceResult.kind === "error") {
    appendMessage("VOICE", voiceResult.text, "system");
    setCoreState("alert");
  }
  await refreshRuntime();
});
