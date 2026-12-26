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

function setCoreState(state) {
  const allowed = Object.prototype.hasOwnProperty.call(STATE_COPY, state);
  const selected = allowed ? state : "idle";
  alertHold = selected === "alert";
  const wrap = document.getElementById("orb-wrap");
  wrap.className = selected + " pywebview-drag-region";
  wrap.setAttribute("aria-label", "ALFRED energy orb, " + selected);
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
