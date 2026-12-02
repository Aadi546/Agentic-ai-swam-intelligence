"""
Test suite for target_app.
These tests expose the unhandled edge cases in target_app/app.py.
"""
import pytest
from target_app.app import process_payment, get_user_role, calculate_average_latency

def test_process_payment_standard():
    result = process_payment("ORD-101", 100.0, 0.10)
    assert result["status"] == "COMPLETED"
    assert result["total"] == 110.0

def test_process_payment_guest_checkout_none_tax():
    # This will fail on the original unpatched app.py!
    result = process_payment("ORD-102", 100.0, None)
    assert result["status"] == "COMPLETED"
    assert result["total"] >= 100.0

def test_get_user_role_standard():
    role = get_user_role({"user_id": "U1", "role": "admin"})
    assert role == "admin"

def test_get_user_role_missing_field():
    # This will fail on unpatched app.py!
    role = get_user_role({"user_id": "U2"})
    assert role in ["user", "guest", "standard_user"]
