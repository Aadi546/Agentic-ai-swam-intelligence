"""Server-side dashboard transport. Credentials never enter Streamlit widgets."""
import os

import httpx

BACKEND_URL = "http://127.0.0.1:8000"


def call_api(method, path, *, json=None):
    if not path.startswith("/") or path.startswith("//") or "://" in path or "\\" in path:
        raise ValueError("Expected a local API path")
    token = os.getenv("REPAIR_API_TOKEN", "")
    if not token:
        raise ValueError("Backend authentication is not configured. Restart using Run-App.cmd.")
    # Do not forward the local token to a proxy, redirect target, or editable URL.
    with httpx.Client(timeout=30, trust_env=False, follow_redirects=False) as client:
        response = client.request(method, BACKEND_URL + path,
                                  headers={"Authorization": "Bearer " + token}, json=json)
        if response.is_error:
            try:
                detail = response.json().get('detail')
            except (ValueError, AttributeError):
                detail = None
            if isinstance(detail, str):
                from .runtime import redact
                detail = redact(detail)
                if response.status_code == 409 and 'archived' in detail.lower():
                    detail += '. Turn on Show archived history, select the repository, click Restore repository, then retry.'
                raise httpx.HTTPStatusError(detail, request=response.request, response=response)
        response.raise_for_status()
        return response.json()
