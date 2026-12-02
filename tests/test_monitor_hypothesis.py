"""
Integration tests for Phase 4: Monitor & Hypothesis Agents.
Verifies exception capturing, stack trace parsing, and LLM diagnostic hypothesis generation.
"""
import pytest
from target_app.app import process_payment
from src.agents.monitor import MonitorAgent
from src.agents.hypothesis import HypothesisAgent

def test_monitor_agent_captures_exception():
    monitor = MonitorAgent()
    
    # 1. Trigger intentional TypeError in target_app
    incident = None
    try:
        process_payment("ORD-ERR-001", subtotal=50.0, tax_rate=None)
    except Exception as e:
        incident = monitor.parse_exception(e)
        
    assert incident is not None
    assert incident["error_type"] == "TypeError"
    assert "NoneType" in incident["error_message"]
    assert "app.py" in incident["affected_file"]
    assert incident["status"] == "DETECTED"
    print(f"\n[+] Captured Incident: {incident['incident_id']} - {incident['error_type']} at line {incident['affected_line']}")

def test_hypothesis_agent_generates_diagnostics():
    monitor = MonitorAgent()
    hypothesis_agent = HypothesisAgent()
    
    try:
        process_payment("ORD-ERR-002", subtotal=75.0, tax_rate=None)
    except Exception as e:
        incident = monitor.parse_exception(e)

    # 2. Feed incident into Hypothesis Agent
    diagnostics = hypothesis_agent.generate_hypotheses(
        error_type=incident["error_type"],
        error_message=incident["error_message"],
        stack_trace=incident["stack_trace"],
        code_context="tax_amount = subtotal * tax_rate\ntotal = subtotal + tax_amount"
    )
    
    assert "hypotheses" in diagnostics
    assert len(diagnostics["hypotheses"]) > 0
    top_h = diagnostics["hypotheses"][0]
    
    assert "confidence" in top_h
    assert top_h["confidence"] > 0.0
    assert len(diagnostics.get("recommended_search_queries", [])) > 0
    
    print(f"\n[+] Top Hypothesis [{top_h['id']}]: {top_h['description']} (Confidence: {top_h['confidence']})")
    print(f"[+] Reasoning: {top_h['reasoning']}")
    print(f"[+] Queries to Vector DB: {diagnostics['recommended_search_queries']}")
