"""
Phase 10: Benchmark Evaluation Script.
Empirically compares:
1. Zero-Shot LLM (No RAG, No Agents)
2. Single-Hop RAG (ChromaDB + Single LLM prompt)
3. Autonomous AI SRE Swarm (Agentic RAG + Multi-Agent LangGraph Closed Loop)
"""
import time
import json
from src.swarm_engine import SRESwarmEngine
from src.rag.vector_store import VectorStoreManager
from configs.llm_config import get_llm
from src.utils.text_utils import extract_text
from target_app.app import process_payment

def benchmark_zero_shot(error_str: str) -> dict:
    """Baseline 1: Zero-Shot LLM (Prompt with error string only)."""
    llm = get_llm(temperature=0.1)
    prompt = f"Diagnose this error and provide the root cause in one sentence:\n{error_str}"
    
    t0 = time.time()
    resp = llm.invoke(prompt)
    latency = time.time() - t0
    
    content = extract_text(resp)
    # Check if correct root cause keywords exist
    has_root_cause = "none" in content.lower() and "tax" in content.lower()
    
    return {
        "approach": "Zero-Shot LLM",
        "latency_sec": round(latency, 2),
        "identified_root_cause": has_root_cause,
        "verified_in_sandbox": False,
        "self_healing_retry": False
    }

def benchmark_single_hop_rag(error_str: str) -> dict:
    """Baseline 2: Single-Hop RAG (Vector lookup + Single LLM prompt)."""
    vsm = VectorStoreManager()
    llm = get_llm(temperature=0.1)
    
    t0 = time.time()
    docs = vsm.similarity_search_with_score(error_str, k=1)
    doc_context = docs[0][0].page_content if docs else ""
    
    prompt = f"Using this reference doc:\n{doc_context}\n\nDiagnose this error:\n{error_str}"
    resp = llm.invoke(prompt)
    latency = time.time() - t0
    
    content = extract_text(resp)
    has_root_cause = "tax" in content.lower() and "none" in content.lower()
    
    return {
        "approach": "Single-Hop RAG",
        "latency_sec": round(latency, 2),
        "identified_root_cause": has_root_cause,
        "verified_in_sandbox": False,
        "self_healing_retry": False
    }

def benchmark_sre_swarm() -> dict:
    """Proposed System: Autonomous AI SRE Swarm."""
    engine = SRESwarmEngine()
    
    caught_exc = None
    try:
        process_payment("ORD-BENCH", subtotal=120.0, tax_rate=None)
    except Exception as e:
        caught_exc = e

    t0 = time.time()
    state = engine.trigger_incident_from_exception(caught_exc)
    latency = time.time() - t0
    
    root_cause = state.get("root_cause", "")
    has_root_cause = "tax_rate" in root_cause.lower() and "none" in root_cause.lower()
    test_passed = state.get("test_results", {}).get("passed", False)
    
    return {
        "approach": "Autonomous AI SRE Swarm",
        "latency_sec": round(latency, 2),
        "identified_root_cause": has_root_cause,
        "confidence": state.get("root_cause_confidence"),
        "verified_in_sandbox": test_passed,
        "self_healing_retry": True
    }

def run_benchmark():
    print("="*60)
    print("AUTONOMOUS AI SRE SWARM - BENCHMARK EVALUATION")
    print("="*60)
    
    err = "TypeError: unsupported operand type(s) for *: 'float' and 'NoneType' in process_payment"
    
    print("\n[*] Evaluating Baseline 1: Zero-Shot LLM...")
    b1 = benchmark_zero_shot(err)
    print(f"    Latency: {b1['latency_sec']}s | Root Cause Identified: {b1['identified_root_cause']}")

    print("\n[*] Evaluating Baseline 2: Single-Hop RAG...")
    b2 = benchmark_single_hop_rag(err)
    print(f"    Latency: {b2['latency_sec']}s | Root Cause Identified: {b2['identified_root_cause']}")

    print("\n[*] Evaluating Proposed: Autonomous AI SRE Swarm...")
    b3 = benchmark_sre_swarm()
    print(f"    Latency: {b3['latency_sec']}s | Root Cause Identified: {b3['identified_root_cause']}")
    print(f"    Confidence: {b3['confidence']} | Verified in Sandbox: {b3['verified_in_sandbox']}")

    print("\n" + "="*60)
    print("COMPARISON SUMMARY")
    print("="*60)
    print(f"{'Approach':<28} | {'Root Cause':<12} | {'Sandbox Verified':<16} | {'Closed-Loop':<12} | {'MTTR (s)'}")
    print("-" * 80)
    print(f"{b1['approach']:<28} | {str(b1['identified_root_cause']):<12} | {str(b1['verified_in_sandbox']):<16} | {str(b1['self_healing_retry']):<12} | {b1['latency_sec']}")
    print(f"{b2['approach']:<28} | {str(b2['identified_root_cause']):<12} | {str(b2['verified_in_sandbox']):<16} | {str(b2['self_healing_retry']):<12} | {b2['latency_sec']}")
    print(f"{b3['approach']:<28} | {str(b3['identified_root_cause']):<12} | {str(b3['verified_in_sandbox']):<16} | {str(b3['self_healing_retry']):<12} | {b3['latency_sec']}")

if __name__ == "__main__":
    run_benchmark()
