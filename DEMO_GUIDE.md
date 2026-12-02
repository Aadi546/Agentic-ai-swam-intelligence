# Demonstration & Operator Walkthrough Guide

Follow these steps to demonstrate the **Autonomous AI SRE Swarm (Agentic RAG)** from beginning to end.

---

## 1. Quick Verification (Terminal)

Verify that all dependencies and test suites pass:

```powershell
# 1. Verify RAG vector retrieval & metadata filtering
python -m pytest tests/test_rag.py -v

# 2. Verify LangGraph state machine & retry loop
python -m pytest tests/test_graph.py -v

# 3. Verify Isolated Sandbox Runner
python -m pytest tests/test_verification_agent.py -v

# 4. Verify End-to-End Autonomous Swarm
python -m pytest tests/test_end_to_end_swarm.py -s -v
```

---

## 2. Interactive Streamlit Dashboard Demo

To present the project visually in an operations center view:

```powershell
python -m streamlit run dashboard/app.py
```

### Demonstration Steps in the Dashboard:
1. **Trigger Incident:** In the left sidebar, choose **"Payment Service: TypeError (Nullable tax_rate)"** and click **"🔥 Inject Fault & Launch Swarm"**.
2. **Watch Live Investigation:**
   - Observe the top metric **"Awaiting HITL Approval"** increment to `1`.
   - In the **"🧠 AI Diagnostics"** tab, see the **98% Confidence Meter** and the exact explanation of why the crash occurred.
3. **Inspect Agentic RAG:**
   - Click the **"📚 Agentic RAG Evidence"** tab to see that the Swarm autonomously retrieved `historical_bugs/bug_001_payment_type_error.md` from ChromaDB.
4. **Inspect Unified Diff & Sandbox Status:**
   - Switch to **"🔧 Proposed Patch & Verification"** to review the unified diff (`--- a/target_app/app.py`, `+++ b/target_app/app.py`) and confirm that the **Isolated Sandbox Status** displays `ALL_TESTS_PASSED`.
5. **Enforce Human-in-the-Loop Gate:**
   - Click **"✅ Approve & Apply Patch"**.
   - Watch the status banner immediately update to **`RESOLVED`** and the patch permanently apply to the target application.

---

## 3. Run Comparative Benchmark

To display the empirical comparison table in terminal:

```powershell
python -m tests.benchmark_evaluation
```
