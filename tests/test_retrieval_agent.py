"""
Unit tests for Phase 5: Retrieval Agent (Agentic RAG).
Verifies multi-hop ChromaDB retrieval and root cause evidence synthesis.
"""
import pytest
from src.agents.retrieval import RetrievalAgent

def test_retrieval_agent_multi_hop_search():
    agent = RetrievalAgent()
    
    queries = [
        "process_payment tax_rate NoneType default handling",
        "TypeError unsupported operand types for float and NoneType"
    ]
    
    evidence = agent.retrieve_evidence(queries=queries, top_k=2)
    assert len(evidence) > 0, "Agent should retrieve relevant knowledge base records"
    
    sources = [e["source"] for e in evidence]
    print(f"\n[+] Retrieved Evidence Sources: {sources}")
    
    # Check that our historical postmortem was matched
    has_postmortem = any("bug_001_payment_type_error" in s for s in sources)
    assert has_postmortem, "Should retrieve historical postmortem #001"

def test_retrieval_agent_root_cause_synthesis():
    agent = RetrievalAgent()
    
    queries = ["process_payment tax_rate NoneType"]
    evidence = agent.retrieve_evidence(queries=queries, top_k=2)
    
    hypotheses = [
        {
            "id": "H1",
            "description": "tax_rate is None causing TypeError when multiplied with subtotal",
            "confidence": 0.90
        }
    ]
    
    synthesis = agent.synthesize_root_cause(
        error_type="TypeError",
        error_message="unsupported operand type(s) for *: 'float' and 'NoneType'",
        hypotheses=hypotheses,
        evidence=evidence
    )
    
    assert "confirmed_root_cause" in synthesis
    assert "confidence" in synthesis
    assert synthesis["confidence"] >= 0.75
    assert "actionable_fix_summary" in synthesis
    
    print(f"\n[+] Confirmed Root Cause: {synthesis['confirmed_root_cause']}")
    print(f"[+] Root Cause Confidence: {synthesis['confidence']}")
    print(f"[+] Actionable Summary: {synthesis['actionable_fix_summary']}")
