"""
Interactive Animated Swarm Pipeline Visualizer.
Renders a custom HTML/CSS/JS simulation of the Autonomous AI SRE Swarm workflow.
"""

def get_swarm_animation_html() -> str:
    """
    Returns a rich interactive HTML/CSS/JS canvas showing agents, message packets,
    and state transitions in real time.
    """
    return """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  body { background: #0f172a; color: #f8fafc; padding: 20px; overflow-x: hidden; }
  
  .canvas-container {
    background: radial-gradient(circle at 50% 50%, #1e293b 0%, #0f172a 100%);
    border: 1px solid #334155;
    border-radius: 16px;
    padding: 24px;
    position: relative;
    box-shadow: 0 10px 30px rgba(0,0,0,0.5);
  }

  .header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 24px;
    padding-bottom: 16px;
    border-bottom: 1px solid #334155;
  }

  .title { font-size: 20px; font-weight: 700; color: #38bdf8; display: flex; align-items: center; gap: 8px; }
  .badge { background: #0284c7; padding: 4px 10px; border-radius: 12px; font-size: 12px; font-weight: 600; text-transform: uppercase; }

  /* Pipeline Grid */
  .pipeline {
    display: grid;
    grid-template-columns: repeat(5, 1fr);
    gap: 16px;
    position: relative;
    margin: 40px 0;
  }

  /* Connecting Track */
  .track-line {
    position: absolute;
    top: 50%;
    left: 8%;
    right: 8%;
    height: 4px;
    background: #334155;
    z-index: 1;
    transform: translateY(-50%);
  }

  .track-progress {
    position: absolute;
    top: 50%;
    left: 8%;
    width: 0%;
    height: 4px;
    background: linear-gradient(90deg, #38bdf8, #818cf8, #34d399);
    z-index: 1;
    transform: translateY(-50%);
    transition: width 0.8s cubic-bezier(0.4, 0, 0.2, 1);
    box-shadow: 0 0 12px rgba(56, 189, 248, 0.8);
  }

  /* Agent Node Card */
  .agent-card {
    background: #1e293b;
    border: 2px solid #334155;
    border-radius: 14px;
    padding: 16px;
    text-align: center;
    position: relative;
    z-index: 2;
    transition: all 0.4s ease;
    cursor: pointer;
  }

  .agent-card:hover {
    transform: translateY(-4px);
    border-color: #64748b;
  }

  .agent-card.active {
    border-color: #38bdf8;
    background: #0f2b48;
    box-shadow: 0 0 24px rgba(56, 189, 248, 0.4);
    transform: translateY(-6px) scale(1.02);
  }

  .agent-card.completed {
    border-color: #34d399;
    background: #063428;
  }

  .agent-icon {
    width: 48px;
    height: 48px;
    border-radius: 12px;
    margin: 0 auto 12px auto;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 22px;
    background: #334155;
    transition: all 0.3s ease;
  }

  .agent-card.active .agent-icon {
    background: #0284c7;
    animation: pulse 1.5s infinite;
  }

  .agent-card.completed .agent-icon {
    background: #059669;
  }

  .agent-name { font-size: 14px; font-weight: 700; color: #f1f5f9; margin-bottom: 4px; }
  .agent-role { font-size: 11px; color: #94a3b8; }
  .agent-status-pill {
    display: inline-block;
    margin-top: 10px;
    font-size: 10px;
    padding: 3px 8px;
    border-radius: 10px;
    background: #334155;
    color: #94a3b8;
    font-weight: 600;
  }
  .agent-card.active .agent-status-pill { background: #0284c7; color: #fff; }
  .agent-card.completed .agent-status-pill { background: #059669; color: #fff; }

  /* Animated Packet */
  .packet {
    position: absolute;
    top: calc(50% - 10px);
    left: 8%;
    width: 20px;
    height: 20px;
    background: #38bdf8;
    border-radius: 50%;
    z-index: 3;
    display: none;
    box-shadow: 0 0 16px #38bdf8, 0 0 32px #38bdf8;
    transform: translateY(-50%);
  }

  /* Live Telemetry Console */
  .console {
    background: #090d16;
    border: 1px solid #1e293b;
    border-radius: 10px;
    padding: 16px;
    font-family: "Courier New", Courier, monospace;
    font-size: 13px;
    height: 180px;
    overflow-y: auto;
    margin-top: 20px;
    color: #a5f3fc;
  }

  .console-line { margin-bottom: 6px; line-height: 1.4; display: flex; gap: 8px; }
  .console-timestamp { color: #64748b; }
  .console-prefix { color: #38bdf8; font-weight: 700; }
  .console-success { color: #4ade80; }
  .console-warn { color: #fbbf24; }

  /* Controls */
  .controls {
    display: flex;
    gap: 12px;
    margin-top: 16px;
    justify-content: flex-end;
  }

  .btn {
    padding: 8px 18px;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
    border: none;
    transition: all 0.2s;
  }

  .btn-primary { background: #0284c7; color: white; }
  .btn-primary:hover { background: #0369a1; }
  .btn-secondary { background: #334155; color: #cbd5e1; }
  .btn-secondary:hover { background: #475569; }

  @keyframes pulse {
    0% { transform: scale(1); box-shadow: 0 0 0 0 rgba(56, 189, 248, 0.7); }
    70% { transform: scale(1.08); box-shadow: 0 0 0 12px rgba(56, 189, 248, 0); }
    100% { transform: scale(1); box-shadow: 0 0 0 0 rgba(56, 189, 248, 0); }
  }
</style>
</head>
<body>

<div class="canvas-container">
  <div class="header">
    <div class="title">
      <span>⚡ Autonomous Multi-Agent Closed-Loop Engine</span>
    </div>
    <div class="badge" id="loop-state">IDLE</div>
  </div>

  <div class="pipeline">
    <div class="track-line"></div>
    <div class="track-progress" id="track-progress"></div>
    <div class="packet" id="data-packet"></div>

    <!-- Agent 1 -->
    <div class="agent-card" id="card-0">
      <div class="agent-icon">🔍</div>
      <div class="agent-name">Monitor Agent</div>
      <div class="agent-role">Telemetry & Stack Trace</div>
      <div class="agent-status-pill" id="pill-0">STANDBY</div>
    </div>

    <!-- Agent 2 -->
    <div class="agent-card" id="card-1">
      <div class="agent-icon">🧠</div>
      <div class="agent-name">Hypothesis Agent</div>
      <div class="agent-role">Chain-of-Thought (Gemini)</div>
      <div class="agent-status-pill" id="pill-1">STANDBY</div>
    </div>

    <!-- Agent 3 -->
    <div class="agent-card" id="card-2">
      <div class="agent-icon">📚</div>
      <div class="agent-name">Retrieval Agent</div>
      <div class="agent-role">ChromaDB Multi-Hop RAG</div>
      <div class="agent-status-pill" id="pill-2">STANDBY</div>
    </div>

    <!-- Agent 4 -->
    <div class="agent-card" id="card-3">
      <div class="agent-icon">🛠️</div>
      <div class="agent-name">Remediation Agent</div>
      <div class="agent-role">AST Syntax Validated Patch</div>
      <div class="agent-status-pill" id="pill-3">STANDBY</div>
    </div>

    <!-- Agent 5 -->
    <div class="agent-card" id="card-4">
      <div class="agent-icon">🧪</div>
      <div class="agent-name">Verification Agent</div>
      <div class="agent-role">Isolated Worktree Sandbox</div>
      <div class="agent-status-pill" id="pill-4">STANDBY</div>
    </div>
  </div>

  <!-- Telemetry Log -->
  <div class="console" id="console-output">
    <div class="console-line">
      <span class="console-timestamp">[00:00:00]</span>
      <span class="console-prefix">SYSTEM:</span>
      <span>Engine ready. Click 'Play Animation' to visualize closed-loop telemetry flow.</span>
    </div>
  </div>

  <div class="controls">
    <button class="btn btn-secondary" onclick="resetAnimation()">Reset</button>
    <button class="btn btn-primary" onclick="startAnimation()">▶ Play Simulation</button>
  </div>
</div>

<script>
  let step = 0;
  let timer = null;
  const positions = ["8%", "28%", "48%", "68%", "88%"];
  const stages = [
    {
      title: "STAGE 1: EXCEPTION DETECTED",
      agent: 0,
      log: "MonitorAgent intercepted unhandled TypeError in target_app/app.py:19 (Nullable tax_rate). Ingesting incident...",
      pill: "INGESTING"
    },
    {
      title: "STAGE 2: DIAGNOSTIC REASONING",
      agent: 1,
      log: "HypothesisAgent invoking Gemini API... Formulated 2 competing hypotheses (H1: Nullable tax_rate multiplication, 90% confidence). Formulated 3 search queries.",
      pill: "REASONING"
    },
    {
      title: "STAGE 3: MULTI-HOP AGENTIC RAG",
      agent: 2,
      log: "RetrievalAgent querying local ChromaDB vector store via SentenceTransformers... Found match in historical_bugs/bug_001_payment_type_error.md (Distance: 0.71). Confirmed Root Cause: 0.98.",
      pill: "RETRIEVING"
    },
    {
      title: "STAGE 4: AST PATCH GENERATION",
      agent: 3,
      log: "RemediationAgent synthesized defensive fallback code. Verified with Python AST (ast.parse() status: CLEAN). Generated unified diff.",
      pill: "SYNTHESIZING"
    },
    {
      title: "STAGE 5: ISOLATED VERIFICATION",
      agent: 4,
      log: "VerificationAgent cloned source to temp worktree 'sre_sandbox_f89a2'. Executing pytest in isolated subprocess... ALL TESTS PASSED (exit code 0).",
      pill: "TESTING"
    },
    {
      title: "STAGE 6: HITL GATEWAY",
      agent: -1,
      log: "Execution halted at LangGraph State Checkpoint. Awaiting human operator approval in Streamlit before applying to production master.",
      pill: "DONE"
    }
  ];

  function log(prefix, text, className) {
    const consoleDiv = document.getElementById("console-output");
    const d = new Date();
    const time = `[${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}:${String(d.getSeconds()).padStart(2,'0')}]`;
    const line = document.createElement("div");
    line.className = "console-line";
    line.innerHTML = `<span class="console-timestamp">${time}</span><span class="console-prefix">${prefix}</span><span class="${className || ''}">${text}</span>`;
    consoleDiv.appendChild(line);
    consoleDiv.scrollTop = consoleDiv.scrollHeight;
  }

  function startAnimation() {
    resetAnimation();
    document.getElementById("loop-state").innerText = "RUNNING";
    document.getElementById("data-packet").style.display = "block";
    nextStep();
  }

  function nextStep() {
    if (step >= stages.length) {
      document.getElementById("loop-state").innerText = "AWAITING APPROVAL";
      document.getElementById("loop-state").style.background = "#eab308";
      log("HITL GATE:", "Human approval required! Click 'Approve & Apply' on the main panel to deploy fix.", "console-warn");
      return;
    }

    const cur = stages[step];
    document.getElementById("loop-state").innerText = cur.title;

    // Move progress bar & packet
    if (cur.agent >= 0) {
      document.getElementById("track-progress").style.width = positions[cur.agent];
      document.getElementById("data-packet").style.left = positions[cur.agent];
      
      // Update cards
      for (let i = 0; i < 5; i++) {
        const card = document.getElementById(`card-${i}`);
        const pill = document.getElementById(`pill-${i}`);
        if (i < cur.agent) {
          card.className = "agent-card completed";
          pill.innerText = "PASSED";
        } else if (i === cur.agent) {
          card.className = "agent-card active";
          pill.innerText = cur.pill;
        } else {
          card.className = "agent-card";
          pill.innerText = "STANDBY";
        }
      }
    } else {
      // Completed all agents
      document.getElementById("track-progress").style.width = "100%";
      for (let i = 0; i < 5; i++) {
        document.getElementById(`card-${i}`).className = "agent-card completed";
        document.getElementById(`pill-${i}`).innerText = "VERIFIED";
      }
    }

    log("AGENT EVENT:", cur.log, step === 4 ? "console-success" : "");
    step++;
    timer = setTimeout(nextStep, 2200);
  }

  function resetAnimation() {
    if (timer) clearTimeout(timer);
    step = 0;
    document.getElementById("loop-state").innerText = "IDLE";
    document.getElementById("loop-state").style.background = "#0284c7";
    document.getElementById("track-progress").style.width = "0%";
    document.getElementById("data-packet").style.display = "none";
    for (let i = 0; i < 5; i++) {
      document.getElementById(`card-${i}`).className = "agent-card";
      document.getElementById(`pill-${i}`).innerText = "STANDBY";
    }
  }
</script>

</body>
</html>
"""
