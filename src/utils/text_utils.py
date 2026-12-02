"""
Common utility functions for response formatting and LLM text extraction.
"""
from typing import Any

def extract_text(response: Any) -> str:
    """
    Safely extract plain text from diverse LangChain message content formats
    (str, list of dicts, multi-part objects).
    """
    if hasattr(response, "content"):
        content = response.content
    else:
        content = response

    if isinstance(content, str):
        return content.strip()
    elif isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text", "")))
            elif hasattr(item, "text"):
                parts.append(str(item.text))
            else:
                parts.append(str(item))
        return " ".join(parts).strip()
    return str(content).strip()
