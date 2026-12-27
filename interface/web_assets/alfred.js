// ALFRED web UI glue code. Talks to the Python backend through pywebview's
// js_api bridge (window.pywebview.api.*), which is injected after the
// 'pywebviewready' event fires.

let busy = false;
let healthTimer = null;
let sessionCount = 0;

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

async function expandToWorkspace() {
  document.body.classList.remove("orb-mode");
  if (window.pywebview && window.pywebview.api && window.pywebview.api.expand_to_workspace) {
    try {
      await window.pywebview.api.expand_to_workspace();
    } catch (error) {
      // Continue showing workspace UI even if resize bridge is unavailable.
    }
  }
  refreshSystemHealth();
  if (!healthTimer) {
    healthTimer = setInterval(refreshSystemHealth, 2000);
  }
  const input = document.getElementById("input");
  if (input) input.focus();
}

async function collapseToOrb() {
  if (healthTimer) {
    clearInterval(healthTimer);
    healthTimer = null;
  }
  document.body.classList.add("orb-mode");
  if (window.pywebview && window.pywebview.api && window.pywebview.api.collapse_to_orb) {
    try {
      await window.pywebview.api.collapse_to_orb();
    } catch (error) {
      // Ignore if bridge is unavailable.
    }
  }
}

async function closeApp() {
  if (window.pywebview && window.pywebview.api && window.pywebview.api.close_app) {
    try {
      await window.pywebview.api.close_app();
    } catch (error) {
      window.close();
    }
  } else {
    window.close();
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

function setupFloatingOrb() {
  const btn = document.getElementById("floating-orb-btn");
  if (!btn) return;

  let dragging = false;
  let moved = false;
  let lastX = 0;
  let lastY = 0;

  btn.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    dragging = true;
    moved = false;
    lastX = e.screenX;
    lastY = e.screenY;
  });

  window.addEventListener("mousemove", (e) => {
    if (!dragging) return;
    const dx = e.screenX - lastX;
    const dy = e.screenY - lastY;
    if (!moved && Math.hypot(dx, dy) < 4) return;
    moved = true;
    lastX = e.screenX;
    lastY = e.screenY;
    if (window.pywebview && window.pywebview.api && window.pywebview.api.move_orb) {
      window.pywebview.api.move_orb(dx, dy);
    }
  });

  window.addEventListener("mouseup", () => {
    if (!dragging) return;
    dragging = false;
    if (!moved) {
      expandToWorkspace();
    }
  });
}

setupFloatingOrb();

window.addEventListener("pywebviewready", () => {
  appendMessage("SYSTEM", "ALFRED web interface ready.", "system");
  if (document.body.classList.contains("orb-mode")) {
    if (window.pywebview && window.pywebview.api && window.pywebview.api.apply_orb_shape) {
      window.pywebview.api.apply_orb_shape();
    }
  } else {
    refreshSystemHealth();
    healthTimer = setInterval(refreshSystemHealth, 2000);
    document.getElementById("input").focus();
  }
});
