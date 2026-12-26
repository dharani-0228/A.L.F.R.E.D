// ALFRED web UI glue code. Talks to the Python backend through pywebview's
// js_api bridge (window.pywebview.api.*), which is injected after the
// 'pywebviewready' event fires.

let busy = false;
let healthTimer = null;

function tickClock() {
  const now = new Date();
  document.getElementById("clock").textContent = now.toLocaleTimeString();
}
setInterval(tickClock, 1000);
tickClock();

function appendMessage(who, text, cls) {
  const transcript = document.getElementById("transcript");
  const row = document.createElement("div");
  row.className = "msg " + cls;
  const whoSpan = document.createElement("span");
  whoSpan.className = "who";
  whoSpan.textContent = who;
  const body = document.createElement("span");
  body.className = "body";
  body.textContent = text;
  row.appendChild(whoSpan);
  row.appendChild(body);
  transcript.appendChild(row);
  transcript.scrollTop = transcript.scrollHeight;
}

function setOrbState(state) {
  const wrap = document.getElementById("orb-wrap");
  wrap.className = state;
  const labels = { idle: "READY", thinking: "THINKING", responding: "ALFRED", alert: "ATTENTION" };
  document.getElementById("orb-label").textContent = labels[state] || "READY";
}

function setBusy(isBusy) {
  busy = isBusy;
  document.getElementById("send-btn").disabled = isBusy;
  document.getElementById("status-bar").textContent = isBusy
    ? "WORKING · PLEASE WAIT"
    : "READY · LOCAL + CLOUD ROUTING";
  if (isBusy) setOrbState("thinking");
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

async function sendMessage() {
  if (busy) return;
  const input = document.getElementById("input");
  const message = input.value.trim();
  if (!message) return;
  input.value = "";
  appendMessage("YOU", message, "user");
  setBusy(true);
  try {
    const result = await window.pywebview.api.send_message(message);
    if (result.kind === "mode") {
      document.getElementById("mode-pill").textContent = result.mode.toUpperCase() + " · READY";
      appendMessage("SYSTEM", result.text, "system");
    } else if (result.kind === "error") {
      appendMessage("SYSTEM", result.text, "system");
      setOrbState("alert");
    } else {
      appendMessage("ALFRED", result.text, "assistant");
      setOrbState("responding");
      setTimeout(() => setOrbState("idle"), 2500);
    }
  } catch (error) {
    appendMessage("SYSTEM", "Unexpected error: " + error, "system");
    setOrbState("alert");
  } finally {
    setBusy(false);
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

window.addEventListener("pywebviewready", () => {
  appendMessage("SYSTEM", "ALFRED web interface ready.", "system");
  refreshSystemHealth();
  healthTimer = setInterval(refreshSystemHealth, 2000);
  document.getElementById("input").focus();
});
