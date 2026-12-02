"""
Autonomous AI SRE Swarm - Master LangGraph State Machine.
Integrates Monitor, Hypothesis, Retrieval, Remediation, and Verification Agents
into an autonomous closed-loop troubleshooting engine with HITL safety gates.
"""
import os
from typing import Dict, Any, Literal
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver

from src.state import SRESwarmState
from src.agents.monitor import MonitorAgent
from src.agents.hypothesis import HypothesisAgent
from src.agents.retrieval import RetrievalAgent
from src.agents.remediation import RemediationAgent
from src.agents.verification import VerificationAgent
from src.utils.diff_utils import apply_snippet_patch

# Initialize agent singletons
monitor_agent = MonitorAgent()
hypothesis_agent = HypothesisAgent()
retrieval_agent = RetrievalAgent()
remediation_agent = RemediationAgent()
verification_agent = VerificationAgent()

def monitor_node(state: SRESwarmState) -> Dict[str, Any]:
    """Agent 1: Ingests incident logs and initializes state."""
    audit = state.get("audit_log", [])
    audit.append(f"MonitorAgent: Registered incident {state.get('incident_id')} for {state.get('error_type')}.")
    return {
        "status": "INVESTIGATING",
        "audit_log": audit
    }

def hypothesis_node(state: SRESwarmState) -> Dict[str, Any]:
    """Agent 2: Formulates competing diagnostic hypotheses."""
    audit = state.get("audit_log", [])
    retry_count = state.get("retry_count", 0)
    
    # Read source context of affected file if available
    code_context = ""
    affected_file = state.get("affected_file")
    if affected_file and os.path.exists(affected_file):
        with open(affected_file, "r", encoding="utf-8") as f:
            code_context = f.read()

    test_failure_trace = ""
    if state.get("test_results") and not state["test_results"].get("passed"):
        test_failure_trace = state["test_results"].get("stderr") or str(state["test_results"].get("failed_tests"))

    diagnostics = hypothesis_agent.generate_hypotheses(
        error_type=state.get("error_type", "UnknownError"),
        error_message=state.get("error_message", ""),
        stack_trace=state.get("stack_trace", ""),
        code_context=code_context,
        test_failure_trace=test_failure_trace
    )
    
    hypotheses = diagnostics.get("hypotheses", [])
    queries = diagnostics.get("recommended_search_queries", [])
    
    audit.append(f"HypothesisAgent: Formulated {len(hypotheses)} hypotheses. Formulated {len(queries)} retrieval queries.")
    
    return {
        "hypotheses": hypotheses,
        "retrieval_queries": queries,
        "audit_log": audit
    }

def retrieval_node(state: SRESwarmState) -> Dict[str, Any]:
    """Agent 3: Multi-hop ChromaDB search and root cause synthesis."""
    audit = state.get("audit_log", [])
    queries = state.get("retrieval_queries", [])
    
    evidence = retrieval_agent.retrieve_evidence(queries=queries, top_k=2)
    synthesis = retrieval_agent.synthesize_root_cause(
        error_type=state.get("error_type", "UnknownError"),
        error_message=state.get("error_message", ""),
        hypotheses=state.get("hypotheses", []),
        evidence=evidence
    )
    
    audit.append(f"RetrievalAgent: Retrieved {len(evidence)} evidence documents. Confirmed root cause with {synthesis.get('confidence', 0.9)} confidence.")
    
    return {
        "retrieved_documents": evidence,
        "root_cause": synthesis.get("confirmed_root_cause"),
        "root_cause_confidence": synthesis.get("confidence", 0.85),
        "audit_log": audit
    }

def remediation_node(state: SRESwarmState) -> Dict[str, Any]:
    """Agent 4: Synthesizes AST-validated code patch."""
    audit = state.get("audit_log", [])
    affected_file = state.get("affected_file", "target_app/app.py")
    
    # Read target source code
    with open(affected_file, "r", encoding="utf-8") as f:
        file_content = f.read()

    patch = remediation_agent.generate_fix(
        target_file_path=affected_file,
        file_content=file_content,
        root_cause=state.get("root_cause", "Unhandled Exception"),
        actionable_summary="Apply defensive error handling and safe default fallbacks.",
        affected_line=state.get("affected_line")
    )
    
    audit.append(f"RemediationAgent: Synthesized patch for {affected_file} (AST status: {patch.get('validation_status')}).")
    
    return {
        "proposed_patch": patch,
        "status": "VERIFYING",
        "audit_log": audit
    }

def verification_node(state: SRESwarmState) -> Dict[str, Any]:
    """Agent 5: Tests proposed patch in isolated sandbox."""
    audit = state.get("audit_log", [])
    patch = state.get("proposed_patch")
    
    if not patch or patch.get("validation_status") != "PASSED":
        test_res = {
            "passed": False,
            "exit_code": 1,
            "stdout": "",
            "stderr": "Patch failed AST validation.",
            "failed_tests": ["ast_validation_failed"]
        }
    else:
        test_res = verification_agent.verify_patch(
            patch=patch,
            test_file="tests/test_service.py",
            specific_test="test_process_payment_guest_checkout_none_tax"
        )
        
    passed = test_res.get("passed", False)
    
    if passed:
        audit.append("VerificationAgent: Isolated sandbox tests PASSED.")
        new_status = "AWAITING_APPROVAL"
        retry_count = state.get("retry_count", 0)
    else:
        retry_count = state.get("retry_count", 0) + 1
        max_retries = state.get("max_retries", 3)
        audit.append(f"VerificationAgent: Sandbox tests FAILED (Attempt {retry_count}/{max_retries}).")
        new_status = "INVESTIGATING" if retry_count < max_retries else "FAILED"
        
    return {
        "test_results": test_res,
        "retry_count": retry_count,
        "status": new_status,
        "audit_log": audit
    }

def human_approval_node(state: SRESwarmState) -> Dict[str, Any]:
    """HITL Gate: Pauses or applies approved patch."""
    audit = state.get("audit_log", [])
    approval = state.get("human_approval")
    patch = state.get("proposed_patch")
    
    if approval == "APPROVED" and patch and patch.get("validation_status") == "PASSED":
        # Apply patch to master project copy
        target_file = patch["target_file"]
        with open(target_file, "r", encoding="utf-8") as f:
            content = f.read()
            
        success, patched, msg = apply_snippet_patch(
            file_content=content,
            original_snippet=patch["original_snippet"],
            replacement_snippet=patch["replacement_snippet"]
        )
        if success:
            with open(target_file, "w", encoding="utf-8") as f:
                f.write(patched)
            audit.append(f"HITL: Patch APPROVED by engineer. Applied to {target_file}.")
            new_status = "RESOLVED"
        else:
            audit.append(f"HITL: Patch APPROVED but application failed: {msg}")
            new_status = "FAILED"
    elif approval == "REJECTED":
        audit.append("HITL: Patch REJECTED by engineer. Closed without code changes.")
        new_status = "FAILED"
    else:
        audit.append("HITL: Workflow halted. Awaiting human approval.")
        new_status = "AWAITING_APPROVAL"
        
    return {
        "status": new_status,
        "audit_log": audit
    }

def verification_router(state: SRESwarmState) -> Literal["hypothesis_node", "human_approval_node"]:
    """Conditional Edge: Routes to reinvestigate loop on failure, or human approval on success."""
    test_results = state.get("test_results", {})
    passed = test_results.get("passed", False)
    retry_count = state.get("retry_count", 0)
    max_retries = state.get("max_retries", 3)

    if passed or retry_count >= max_retries:
        return "human_approval_node"
    return "hypothesis_node"

def build_sre_graph(checkpointer=None):
    """Compiles the complete LangGraph workflow."""
    graph = StateGraph(SRESwarmState)
    
    graph.add_node("monitor_node", monitor_node)
    graph.add_node("hypothesis_node", hypothesis_node)
    graph.add_node("retrieval_node", retrieval_node)
    graph.add_node("remediation_node", remediation_node)
    graph.add_node("verification_node", verification_node)
    graph.add_node("human_approval_node", human_approval_node)
    
    graph.add_edge(START, "monitor_node")
    graph.add_edge("monitor_node", "hypothesis_node")
    graph.add_edge("hypothesis_node", "retrieval_node")
    graph.add_edge("retrieval_node", "remediation_node")
    graph.add_edge("remediation_node", "verification_node")
    
    graph.add_conditional_edges(
        "verification_node",
        verification_router,
        {
            "hypothesis_node": "hypothesis_node",
            "human_approval_node": "human_approval_node"
        }
    )
    
    graph.add_edge("human_approval_node", END)
    return graph.compile(checkpointer=checkpointer)
