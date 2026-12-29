// ALFRED web UI glue code. Talks to the Python backend through pywebview's
// js_api bridge (window.pywebview.api.*), which is injected after the
// 'pywebviewready' event fires.

let busy = false;
let healthTimer = null;
let sessionCount = 0;
let workspaceExpanded = false;

function formatTime(date = new Date()) {
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function formatShortTime(date = new Date()) {
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function tickClock() {
  document.getElementById("clock").textContent = formatTime();
}
setInterval(tickClock, 1000);
tickClock();

function toggleSidebar() {
  document.getElementById("app").classList.toggle("sidebar-collapsed");
}

// true only when running inside the pywebview native window (as opposed
// to a plain browser tab, e.g. while previewing this file directly).
function hasPywebviewApi() {
  return !!(window.pywebview && window.pywebview.api);
}

function expandWorkspace() {
  document.documentElement.classList.remove("mode-orb");
  document.documentElement.classList.add("mode-workspace");
  document.getElementById("launcher").classList.add("is-hidden");
  document.getElementById("app").classList.remove("is-hidden");
  workspaceExpanded = true;
  // Grows the real OS window from the small transparent orb to the full
  // workspace size (interface/web_ui.py); a no-op outside pywebview.
  if (hasPywebviewApi() && window.pywebview.api.expand_workspace) {
    window.pywebview.api.expand_workspace();
  }
  const input = document.getElementById("input");
  if (input) input.focus();
}

function collapseToOrb() {
  document.documentElement.classList.remove("mode-workspace");
  document.documentElement.classList.add("mode-orb");
  document.getElementById("app").classList.add("is-hidden");
  document.getElementById("launcher").classList.remove("is-hidden");
  workspaceExpanded = false;
  // Shrinking to the orb always goes through Api.collapse_to_orb's own
  // fixed orb-sized rect, so any "maximized" state no longer applies -
  // reset the toggle button so it reads correctly next time the
  // workspace opens (it always reopens at the normal workspace size,
  // never still-maximized).
  workspaceMaximized = false;
  const maximizeBtn = document.getElementById("maximize-btn");
  if (maximizeBtn) {
    maximizeBtn.textContent = "▢";
    maximizeBtn.title = "Maximize window";
  }
  if (hasPywebviewApi() && window.pywebview.api.collapse_to_orb) {
    window.pywebview.api.collapse_to_orb();
  }
}

function quitApp() {
  if (hasPywebviewApi() && window.pywebview.api.quit_app) {
    window.pywebview.api.quit_app();
  }
}

let workspaceMaximized = false;

function minimizeWindow() {
  // True OS-level minimize (to the taskbar), distinct from collapseToOrb()
  // above (which shrinks the same window down to the small floating-orb
  // size instead of hiding it). Only meaningful once the workspace is
  // open - the orb window itself is tiny and frameless, with nothing
  // useful to minimize to.
  if (hasPywebviewApi() && window.pywebview.api.minimize_window) {
    window.pywebview.api.minimize_window();
  }
}

function toggleMaximize() {
  workspaceMaximized = !workspaceMaximized;
  const maximizeBtn = document.getElementById("maximize-btn");
  if (maximizeBtn) {
    maximizeBtn.textContent = workspaceMaximized ? "❐" : "▢";
    maximizeBtn.title = workspaceMaximized ? "Restore window" : "Maximize window";
  }
  if (hasPywebviewApi() && window.pywebview.api.toggle_maximize) {
    window.pywebview.api.toggle_maximize();
  }
}

function hideWelcomeBanner() {
  const banner = document.getElementById("welcome-banner");
  if (banner) banner.style.display = "none";
}

function showWelcomeBanner() {
  const banner = document.getElementById("welcome-banner");
  if (banner) banner.style.display = "";
}

function clearChat() {
  if (busy) return;
  const transcript = document.getElementById("transcript");
  const banner = document.getElementById("welcome-banner");
  transcript.innerHTML = "";
  if (banner) {
    transcript.appendChild(banner);
    showWelcomeBanner();
  }
  setOrbState("idle");
  document.getElementById("input").focus();
}

function recordActivity(label) {
  sessionCount += 1;
  const countEl = document.getElementById("session-count");
  const logEl = document.getElementById("activity-log");
  if (countEl) countEl.textContent = String(sessionCount);
  if (!logEl) return;

  if (sessionCount === 1) {
    logEl.innerHTML = "";
  }
  const line = document.createElement("div");
  line.className = "log-line";
  line.textContent = `${formatShortTime()}  ${label}`;
  logEl.prepend(line);
  while (logEl.children.length > 20) {
    logEl.removeChild(logEl.lastChild);
  }
}

function appendMessage(who, text, cls, isError = false) {
  if (cls === "user" || cls === "assistant") {
    hideWelcomeBanner();
  }
  const transcript = document.getElementById("transcript");
  const row = document.createElement("div");
  row.className = "msg " + cls + (isError ? " error" : "");

  if (cls !== "system") {
    const meta = document.createElement("div");
    meta.className = "msg-meta";
    const whoSpan = document.createElement("span");
    whoSpan.className = "who";
    whoSpan.textContent = who;
    const timeSpan = document.createElement("span");
    timeSpan.textContent = formatShortTime();
    meta.appendChild(whoSpan);
    meta.appendChild(timeSpan);
    row.appendChild(meta);
  }

  const body = document.createElement("div");
  body.className = "body";
  body.textContent = text;
  row.appendChild(body);
  transcript.appendChild(row);
  transcript.scrollTop = transcript.scrollHeight;
}

function showTypingIndicator() {
  removeTypingIndicator();
  const transcript = document.getElementById("transcript");
  const el = document.createElement("div");
  el.id = "typing-indicator";
  el.className = "typing-indicator";
  el.innerHTML = '<span class="typing-dot"></span><span class="typing-dot"></span><span class="typing-dot"></span>';
  transcript.appendChild(el);
  transcript.scrollTop = transcript.scrollHeight;
}

function removeTypingIndicator() {
  const existing = document.getElementById("typing-indicator");
  if (existing) existing.remove();
}

function setOrbState(state) {
  const wrap = document.getElementById("orb-wrap");
  wrap.className = state;
  const labels = { idle: "READY", thinking: "THINKING", responding: "ALFRED", alert: "ATTENTION" };
  document.getElementById("orb-label").textContent = labels[state] || "READY";
  // Mirror the same state onto the floating launcher orb so it keeps
  // reacting to voice/activity even while the workspace is minimized.
  const launcherOrb = document.getElementById("launcher-orb");
  if (launcherOrb) launcherOrb.className = state;
}

function setActiveMode(mode) {
  const normalized = String(mode || "auto").toLowerCase();
  document.getElementById("mode-pill").textContent = normalized.toUpperCase() + " · READY";
  document.querySelectorAll(".mode-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.mode === normalized);
  });
}

function setBusy(isBusy) {
  busy = isBusy;
  document.getElementById("send-btn").disabled = isBusy;
  document.getElementById("status-bar").textContent = isBusy
    ? "WORKING · PLEASE WAIT"
    : "READY · LOCAL + CLOUD ROUTING";
  if (isBusy) {
    setOrbState("thinking");
    showTypingIndicator();
  } else {
    removeTypingIndicator();
  }
}

function prefill(text) {
  const input = document.getElementById("input");
  input.value = text;
  input.focus();
}

function quickAction(command) {
  if (busy) return;
  const input = document.getElementById("input");
  input.value = command;
  sendMessage();
}

function switchMode(mode) {
  if (busy) return;
  quickAction("mode " + mode);
}

async function sendMessage() {
  if (busy) return;
  const input = document.getElementById("input");
  const message = input.value.trim();
  if (!message) return;
  input.value = "";
  appendMessage("YOU", message, "user");
  recordActivity(message);
  setBusy(true);
  try {
    const result = await window.pywebview.api.send_message(message);
    removeTypingIndicator();
    if (result.kind === "mode") {
      setActiveMode(result.mode);
      appendMessage("SYSTEM", result.text, "system");
      setOrbState("idle");
    } else if (result.kind === "error") {
      appendMessage("SYSTEM", result.text, "system", true);
      setOrbState("alert");
    } else {
      appendMessage("ALFRED", result.text, "assistant");
      setOrbState("responding");
      setTimeout(() => setOrbState("idle"), 2500);
    }
  } catch (error) {
    removeTypingIndicator();
    appendMessage("SYSTEM", "Unexpected error: " + error, "system", true);
    setOrbState("alert");
  } finally {
    setBusy(false);
    input.focus();
  }
}

document.getElementById("input").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    sendMessage();
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && workspaceExpanded) {
    collapseToOrb();
  }
});

// The floating orb window is frameless (no native close button), so the
// desktop-app convention of right-click-to-exit lives here instead.
const launcherOrbButton = document.getElementById("launcher-orb");
if (launcherOrbButton) {
  launcherOrbButton.addEventListener("contextmenu", (event) => {
    event.preventDefault();
    if (confirm("Exit ALFRED?")) {
      quitApp();
    }
  });
}

const RING_CIRCUMFERENCE = 2 * Math.PI * 23;

function setGauge(id, percent, danger) {
  const circle = document.getElementById(id);
  const svg = circle.closest("svg");
  const clamped = Math.max(0, Math.min(100, percent));
  const offset = RING_CIRCUMFERENCE * (1 - clamped / 100);
  circle.style.strokeDashoffset = offset;
  circle.style.stroke = danger ? "#ff6b6b" : "#3fa9ff";
  svg.querySelector("text").textContent = Math.round(clamped) + "%";
}

async function refreshSystemHealth() {
  try {
    const stats = await window.pywebview.api.get_system_health();
    if (stats.error) {
      document.getElementById("health-status").textContent = stats.error;
      return;
    }
    setGauge("gauge-cpu", stats.cpu_percent, stats.cpu_percent >= 90);
    setGauge("gauge-ram", stats.memory_percent, stats.memory_percent >= 90);
    setGauge("gauge-disk", stats.disk_percent, stats.disk_percent >= 90);
    document.getElementById("health-status").textContent = "live · updates every 2s";
  } catch (error) {
    document.getElementById("health-status").textContent = "System health monitoring is unavailable.";
  }
}

window.addEventListener("pywebviewready", () => {
  appendMessage("SYSTEM", "ALFRED web interface ready.", "system");
  refreshSystemHealth();
  healthTimer = setInterval(refreshSystemHealth, 2000);
  // Workspace starts minimized to the floating orb; expandWorkspace()
  // focuses the input once the person opens it.
});
