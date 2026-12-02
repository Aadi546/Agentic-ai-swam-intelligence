"""
Unit tests for Phase 6: Remediation Agent.
Verifies code patch synthesis, AST validation, and unified diff creation.
"""
import pytest
from src.agents.remediation import RemediationAgent
from src.utils.diff_utils import validate_python_syntax

def test_remediation_agent_generates_valid_patch():
    agent = RemediationAgent()
    
    with open("target_app/app.py", "r", encoding="utf-8") as f:
        original_code = f.read()

    root_cause = "tax_rate is None during guest checkout, causing TypeError on multiplication."
    actionable_summary = "Add fallback tax_rate = tax_rate if tax_rate is not None else 0.0"

    patch = agent.generate_fix(
        target_file_path="target_app/app.py",
        file_content=original_code,
        root_cause=root_cause,
        actionable_summary=actionable_summary,
        affected_line=19
    )

    assert "target_file" in patch
    assert "original_snippet" in patch
    assert "replacement_snippet" in patch
    assert patch.get("validation_status") == "PASSED", f"Validation failed: {patch.get('validation_error')}"
    assert len(patch["diff_unified"]) > 0
    
    # Verify resulting code parses with Python AST
    valid, err = validate_python_syntax(patch["patched_code"])
    assert valid, f"AST verification failed: {err}"

    print(f"\n[+] Generated Patch Explanation: {patch['explanation']}")
    print(f"[+] Unified Diff:\n{patch['diff_unified']}")
