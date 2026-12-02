"""
End-to-End Orchestration Test for Phase 8.
Triggers a live exception in target_app, runs the 5-agent LangGraph closed loop,
verifies that tests pass in sandbox isolation, pauses for HITL, and applies the approved fix.
"""
import pytest
from target_app.app import process_payment
from src.swarm_engine import SRESwarmEngine

def test_full_autonomous_swarm_lifecycle():
    engine = SRESwarmEngine()
    
    # 1. Trigger actual exception in target_app
    caught_exception = None
    try:
        process_payment("ORD-E2E-LIVE", subtotal=88.5, tax_rate=None)
    except Exception as e:
        caught_exception = e

    assert caught_exception is not None, "Exception should be raised by target_app"

    # 2. Trigger Autonomous AI SRE Swarm
    print("\n[*] Triggering Autonomous AI SRE Swarm with live incident...")
    swarm_state = engine.trigger_incident_from_exception(caught_exception)

    # 3. Verify swarm execution results
    print(f"\n[+] Incident ID: {swarm_state['incident_id']}")
    print(f"[+] Root Cause: {swarm_state['root_cause']}")
    print(f"[+] Root Cause Confidence: {swarm_state['root_cause_confidence']}")
    print(f"[+] Sandbox Test Status: {swarm_state['test_results']['summary']}")
    print(f"[+] Proposed Diff:\n{swarm_state['proposed_patch']['diff_unified']}")

    assert swarm_state["status"] == "AWAITING_APPROVAL"
    assert swarm_state["test_results"]["passed"] is True
    assert len(swarm_state["hypotheses"]) > 0
    assert len(swarm_state["retrieved_documents"]) > 0

    # 4. Simulate Human Approval
    print("[*] Submitting Engineer Approval (HITL Gate)...")
    final_state = engine.submit_human_decision(
        thread_id=swarm_state["thread_id"],
        current_state=swarm_state,
        decision="APPROVED"
    )

    print(f"[+] Final Workflow Status: {final_state['status']}")
    assert final_state["status"] == "RESOLVED"
    print("\n[+] Audit Trail:")
    for log_entry in final_state["audit_log"]:
        print(f"  - {log_entry}")
