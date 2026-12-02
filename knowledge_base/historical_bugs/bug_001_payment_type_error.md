# Incident POST-MORTEM #001: TypeError in Payment Processing

**Date:** 2026-05-12  
**Component:** `target_app.payment_service.process_payment`  
**Severity:** HIGH  
**Error Signature:**
`TypeError: unsupported operand type(s) for +: 'NoneType' and 'float'`

### Root Cause
The `tax_rate` attribute in the payment payload was optional and defaults to `None` when customers checkout with guest profiles. The function attempted direct arithmetic `subtotal + (subtotal * tax_rate)` without performing a fallback check.

### Resolution & Patch
We introduced a default fallback assignment:
```python
# Before:
tax_amount = subtotal * tax_rate

# After:
safe_tax_rate = tax_rate if tax_rate is not None else 0.05
tax_amount = subtotal * safe_tax_rate
```
Unit test `tests/test_payment.py::test_guest_checkout_tax_none` was added to prevent regression.
