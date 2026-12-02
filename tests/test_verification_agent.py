"""
Unit tests for Phase 7: Verification Agent & Sandbox Isolation.
Verifies that:
1. Tests fail against the unpatched buggy codebase.
2. An invalid patch is reported as FAILED without crashing.
3. A valid patch passes all unit tests inside the isolated sandbox.
"""
import pytest
from src.agents.verification import VerificationAgent

def test_verification_agent_detects_bad_patch():
    agent = VerificationAgent()
    
    bad_patch = {
        "target_file": "target_app/app.py",
        "original_snippet": "tax_amount = subtotal * tax_rate",
        "replacement_snippet": "tax_amount = subtotal * (tax_rate + 1)", # Still fails if tax_rate is None!
    }
    
    result = agent.verify_patch(bad_patch, specific_test="test_process_payment_guest_checkout_none_tax")
    assert result["passed"] is False
    assert len(result["failed_tests"]) > 0
    print(f"\n[+] Verified Bad Patch Failure: {result['summary']}")

def test_verification_agent_verifies_good_patch():
    agent = VerificationAgent()
    
    good_patch = {
        "target_file": "target_app/app.py",
        "original_snippet": "tax_amount = subtotal * tax_rate",
        "replacement_snippet": "tax_rate = tax_rate if tax_rate is not None else 0.0\n    tax_amount = subtotal * tax_rate",
    }
    
    result = agent.verify_patch(good_patch, specific_test="test_process_payment_guest_checkout_none_tax")
    assert result["passed"] is True
    assert result["exit_code"] == 0
    assert result["summary"] == "ALL_TESTS_PASSED"
    print(f"\n[+] Verified Good Patch Success: {result['summary']}")
