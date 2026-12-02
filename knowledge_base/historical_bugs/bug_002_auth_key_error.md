# Incident POST-MORTEM #002: KeyError in User Authentication Profile

**Date:** 2026-06-20  
**Component:** `target_app.auth_service.get_user_role`  
**Severity:** MEDIUM  
**Error Signature:**
`KeyError: 'role'`

### Root Cause
Legacy user records stored prior to schema migration v2 did not possess a `'role'` field in their JSON metadata dictionary. When accessing `user['role']` directly, an unhandled `KeyError` was raised.

### Resolution & Patch
Replaced direct subscript access with `.get()` using a safe default role:
```python
# Before:
role = user_dict['role']

# After:
role = user_dict.get('role', 'standard_user')
```
