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
  idle: ["01 — IDLE", "No active command. Calm, steady glow."],
  listening: ["LISTENING", "Microphone active. Waiting for your verified voice or input."],
  thinking: ["02 — THINKING", "Routing the request and working through the response."],
  responding: ["03 — RESPONDING", "A brighter pulse as ALFRED's answer arrives."],
  acting: ["ACTING", "Executing a requested desktop or system action."],
  alert: ["04 — ALERT", "Needs attention. The request could not be completed."]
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
  boot:      { spin: 3.4, scan: 2.6, pulse: 1.8, amp: 0.10, tighten: 0, warm: 0 },
  idle:      { spin: 0.30, scan: 0.55, pulse: 0.28, amp: 0.045, tighten: 0, warm: 0 },
  listening: { spin: 0.75, scan: 0.90, pulse: 1.30, amp: 0.075, tighten: 1, warm: 0 },
  thinking:  { spin: 2.20, scan: 4.20, pulse: 3.00, amp: 0.090, tighten: 0, warm: 0 },
  speaking:  { spin: 0.80, scan: 1.20, pulse: 1.00, amp: 0.050, tighten: 0, warm: 0 },
  alert:     { spin: 0.50, scan: 0.80, pulse: 2.40, amp: 0.070, tighten: 0, warm: 1 }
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
    this.rotTicks = 0;
    this.rotArcs = 0;
    this.rotScan = 0;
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
    this.rotTicks += dt * 9 * this.params.spin;
    this.rotArcs -= dt * 38 * this.params.spin;
    this.rotScan += dt * 75 * this.params.scan;
    this.draw();
    requestAnimationFrame((time) => this.tick(time));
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
    const glow = 0.8 + 0.2 * pulse;
    const accent = blendHex("#3de6ff", "#ffb02e", p.warm);
    const dark = "#050a12";

    ctx.clearRect(0, 0, width, height);
    ctx.save();
    ctx.lineCap = "round";
    ctx.lineJoin = "round";

    // The native orb's solid circular backing and soft outer halo.
    const halo = ctx.createRadialGradient(cx, cy, radius * 0.18, cx, cy, radius);
    halo.addColorStop(0, "rgba(13, 58, 82, 0.32)");
    halo.addColorStop(0.72, "rgba(8, 34, 56, 0.18)");
    halo.addColorStop(1, "rgba(5, 10, 18, 0)");
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(cx, cy, radius, 0, Math.PI * 2);
    ctx.fill();

    const discRadius = radius * 0.93;
    ctx.fillStyle = "#0a2238";
    ctx.beginPath();
    ctx.arc(cx, cy, discRadius, 0, Math.PI * 2);
    ctx.fill();

    // Four subtle halo outlines.
    for (let i = 0; i < 4; i += 1) {
      const r = radius * (0.995 - 0.02 * i);
      ctx.strokeStyle = blendHex(dark, accent, (0.6 - 0.12 * i) * glow);
      ctx.globalAlpha = 0.9;
      ctx.lineWidth = 0.75;
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;

    // 24 radial tick marks from the native compact OrbCore.
    const tickRotation = this.rotTicks * Math.PI / 180;
    for (let i = 0; i < 24; i += 1) {
      const angle = Math.PI * 2 * i / 24 + tickRotation;
      const longTick = i % 4 === 0;
      const inner = radius * (longTick ? 0.82 : 0.86);
      const outer = radius * 0.90;
      ctx.strokeStyle = blendHex(dark, accent, longTick ? 0.72 : 0.32);
      ctx.globalAlpha = glow;
      ctx.lineWidth = longTick ? 1.45 : 0.85;
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(angle) * inner, cy + Math.sin(angle) * inner);
      ctx.lineTo(cx + Math.cos(angle) * outer, cy + Math.sin(angle) * outer);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;

    // Counter-rotating segmented arc rings.
    const arcRadius = radius * (0.77 - 0.03 * p.tighten * (0.6 + 0.4 * pulse));
    ctx.lineWidth = Math.max(1.4, radius * 0.04);
    ctx.shadowColor = accent;
    ctx.shadowBlur = radius * 0.10;
    for (let i = 0; i < 2; i += 1) {
      const start = (this.rotArcs + i * 180) * Math.PI / 180;
      ctx.strokeStyle = blendHex(dark, accent, 0.68 + 0.25 * glow);
      ctx.beginPath();
      ctx.arc(cx, cy, arcRadius, start, start + 110 * Math.PI / 180);
      ctx.stroke();
    }
    ctx.shadowBlur = 0;

    // Thin guide ring.
    ctx.strokeStyle = blendHex(dark, accent, 0.2);
    ctx.lineWidth = 0.8;
    ctx.beginPath();
    ctx.arc(cx, cy, radius * 0.72, 0, Math.PI * 2);
    ctx.stroke();

    // The moving radar scan arc has a brighter leading head.
    const scanRadius = radius * 0.675;
    const scanBusy = Math.max(0, Math.min(1, (p.scan - 0.9) / 3));
    const scanHead = 26 + 36 * scanBusy;
    ctx.lineWidth = Math.max(1.6, radius * 0.03);
    ctx.shadowColor = accent;
    ctx.shadowBlur = radius * 0.12;
    ctx.strokeStyle = blendHex(dark, accent, 0.95);
    ctx.beginPath();
    const scanStart = this.rotScan * Math.PI / 180;
    ctx.arc(cx, cy, scanRadius, scanStart, scanStart + scanHead * Math.PI / 180);
    ctx.stroke();
    ctx.shadowBlur = 0;

    // Nested luminous reactor core, matching the native OrbCore gradients.
    const coreScale = 1 + p.amp * (pulse - 0.5) * 2;
    const coreRadius = radius * 0.27 * coreScale;
    ctx.save();
    ctx.shadowColor = accent;
    ctx.shadowBlur = radius * 0.24;
    const coreGradient = ctx.createRadialGradient(
      cx - coreRadius * 0.34, cy - coreRadius * 0.38, coreRadius * 0.05,
      cx, cy, coreRadius * 1.08
    );
    coreGradient.addColorStop(0, "#ffffff");
    coreGradient.addColorStop(0.18, blendHex(accent, "#ffffff", 0.72));
    coreGradient.addColorStop(0.48, accent);
    coreGradient.addColorStop(0.82, blendHex("#0a2238", accent, 0.56));
    coreGradient.addColorStop(1, "#061421");
    ctx.fillStyle = coreGradient;
    ctx.beginPath();
    ctx.arc(cx, cy, coreRadius, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    for (let k = 1; k < 7; k += 1) {
      const r = coreRadius * (1 - k * 0.13);
      const ring = ctx.createRadialGradient(
        cx - r * 0.33, cy - r * 0.38, 0, cx, cy, r
      );
      ring.addColorStop(0, "#ffffff");
      ring.addColorStop(0.48, blendHex(accent, "#ffffff", 0.32));
      ring.addColorStop(1, accent);
      ctx.fillStyle = ring;
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.fill();
    }

    // Small highlight dot for the glossy glass-like reactor surface.
    ctx.globalAlpha = 0.78;
    ctx.fillStyle = "#ffffff";
    ctx.shadowColor = "#b9f3ff";
    ctx.shadowBlur = radius * 0.08;
    ctx.beginPath();
    ctx.arc(cx - coreRadius * 0.35, cy - coreRadius * 0.38, Math.max(0.8, radius * 0.018), 0, Math.PI * 2);
    ctx.fill();
    // The native compact orb overlays a microphone badge only while voice mode is active.
    if (this.voiceEnabled) {
      const badgeSize = Math.max(18, radius * 0.58);
      const badgeX = cx + radius * 0.68;
      const badgeY = cy - radius * 0.66;
      const badgeColor = this.voiceState === "processing"
        ? "#ffb02e"
        : this.voiceState === "speaking" ? "#b9f3ff" : "#3de6ff";
      const badgeRadius = badgeSize * 0.5;
      ctx.save();
      ctx.shadowColor = badgeColor;
      ctx.shadowBlur = 5;
      ctx.fillStyle = "#061521";
      ctx.strokeStyle = badgeColor;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.arc(badgeX, badgeY, badgeRadius, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.shadowBlur = 0;
      ctx.strokeStyle = badgeColor;
      ctx.fillStyle = badgeColor;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.roundRect(
        badgeX - badgeSize * 0.12,
        badgeY - badgeSize * 0.31,
        badgeSize * 0.24,
        badgeSize * 0.47,
        badgeSize * 0.12
      );
      ctx.fill();
      ctx.beginPath();
      ctx.arc(
        badgeX,
        badgeY + badgeSize * 0.07,
        badgeSize * 0.25,
        Math.PI * 0.12,
        Math.PI * 0.88
      );
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(badgeX, badgeY + badgeSize * 0.32);
      ctx.lineTo(badgeX, badgeY + badgeSize * 0.42);
      ctx.moveTo(badgeX - badgeSize * 0.14, badgeY + badgeSize * 0.42);
      ctx.lineTo(badgeX + badgeSize * 0.14, badgeY + badgeSize * 0.42);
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

function appendMessage(who, message, role) {
  const transcript = document.getElementById("transcript");
  const row = document.createElement("div");
  row.className = "msg " + role;
  const name = document.createElement("span");
  name.className = "who";
  name.textContent = who;
  const body = document.createElement("span");
  body.className = "body";
  body.textContent = message;
  row.appendChild(name);
  row.appendChild(body);
  transcript.appendChild(row);
  transcript.scrollTop = transcript.scrollHeight;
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
  }, 1900);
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
