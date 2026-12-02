"""
Unit tests for Phase 3: LangGraph Workflow Engine.
Verifies state routing, loopback on simulated test failure, retry limits, and HITL termination.
"""
import pytest
from src.workflow.graph import build_sre_graph
from src.workflow.checkpointer import get_checkpointer

def test_graph_happy_path():
    """Verify that a passing test routes directly to AWAITING_APPROVAL."""
    checkpointer = get_checkpointer()
    app = build_sre_graph(checkpointer=checkpointer)
    
    initial_state = {
        "incident_id": "INC-001",
        "error_type": "TypeError",
        "error_message": "unsupported operand type(s) for +: 'NoneType' and 'float'",
        "stack_trace": "File 'app.py', line 42",
        "test_results": {"passed": True},
        "retry_count": 0,
        "max_retries": 3,
        "audit_log": []
    }
    
    config = {"configurable": {"thread_id": "thread-1"}}
    final_state = app.invoke(initial_state, config=config)
    
    assert final_state["status"] == "AWAITING_APPROVAL"
    assert "VerificationAgent: Sandbox tests PASSED." in final_state["audit_log"]

def test_graph_retry_loop_on_failure():
    """Verify that a failing test triggers retry loop until max_retries is reached."""
    checkpointer = get_checkpointer()
    app = build_sre_graph(checkpointer=checkpointer)
    
    initial_state = {
        "incident_id": "INC-002",
        "error_type": "KeyError",
        "error_message": "role",
        "stack_trace": "File 'auth.py', line 19",
        "test_results": {"passed": False},  # Always fails
        "retry_count": 0,
        "max_retries": 2,
        "audit_log": []
    }
    
    config = {"configurable": {"thread_id": "thread-2"}}
    final_state = app.invoke(initial_state, config=config)
    
    # Should have looped until retry_count reached max_retries (2), then exited
    assert final_state["retry_count"] >= 2
    assert final_state["status"] in ["FAILED", "AWAITING_APPROVAL"]
    print(f"\n[+] Retry history audit log: {final_state['audit_log']}")
