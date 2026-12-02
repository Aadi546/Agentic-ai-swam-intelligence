# Incident POST-MORTEM #003: Database Connection Timeout Under High Load

**Date:** 2026-08-04  
**Component:** `target_app.database.get_connection`  
**Severity:** CRITICAL  
**Error Signature:**
`TimeoutError: Database pool exhausted after 30000ms`

### Root Cause
Application workers opened connections inside long-running batch loops without closing or releasing them back into the connection pool within a `finally:` block.

### Resolution & Patch
Wrapped database operations inside context managers (`with db.get_connection() as conn:`) ensuring guaranteed cleanup even on exceptions.
