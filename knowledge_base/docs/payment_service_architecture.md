# Architecture Reference: Payment Service & Billing Specs

### Overview
The `payment_service` handles credit card charging, discount calculation, and invoice serialization.

### Invariants & Requirements
1. **Currency Handling:** All monetary quantities are floating-point numbers rounded to 2 decimal places.
2. **Nullable Fields:** Guest checkouts may omit `user_id`, `loyalty_tier`, and `tax_rate`. Any calculation must guard against `NoneType`.
3. **API Contracts:** `process_payment(order_id: str, subtotal: float, tax_rate: Optional[float]) -> dict`
   - Must return `{ "status": "COMPLETED", "total": float }`.
   - Never raise unhandled exceptions to callers; must log and return structured error codes if order_id is invalid.
