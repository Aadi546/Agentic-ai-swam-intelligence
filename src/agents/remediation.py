"""
Agent 4: Remediation Agent.
Synthesizes structured code patches based on root cause diagnostics, AST checks,
and surrounding source context.
"""
import json
import os
from typing import Dict, Any, Optional
from configs.llm_config import get_llm
from src.utils.text_utils import extract_text
from src.utils.diff_utils import validate_python_syntax, generate_unified_diff, apply_snippet_patch

class RemediationAgent:
    """
    Generates structured, AST-validated code fixes for identified software failures.
    """
    def __init__(self):
        self.llm = get_llm(temperature=0.1)

    def generate_fix(
        self,
        target_file_path: str,
        file_content: str,
        root_cause: str,
        actionable_summary: str,
        affected_line: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Generates a targeted code patch for the specified file and verified root cause.
        """
        prompt = f"""
You are the Remediation Agent in an Autonomous AI SRE Swarm.
Your task is to write a minimal, robust code patch to resolve this incident.

TARGET FILE: {target_file_path}
AFFECTED LINE APPROXIMATION: {affected_line or 'Unknown'}

CONFIRMED ROOT CAUSE:
{root_cause}

RECOMMENDED ACTION:
{actionable_summary}

FULL SOURCE CODE:
```python
{file_content}
```

INSTRUCTIONS:
1. Identify the exact lines of code that need modification.
2. Provide an exact 'original_snippet' copied verbatim from the source code.
3. Provide the 'replacement_snippet' that fixes the issue safely (defensive null checks, fallback defaults, error handling).
4. Provide a technical 'explanation' of why this fix is safe.
5. Return ONLY a strict JSON object with this structure:
{{
  "target_file": "{target_file_path}",
  "original_snippet": "...",
  "replacement_snippet": "...",
  "explanation": "..."
}}
Do NOT wrap the JSON in markdown code blocks. Output ONLY the raw JSON object.
"""
        response = self.llm.invoke(prompt)
        raw_text = extract_text(response)
        
        if "```" in raw_text:
            raw_text = raw_text.split("```json")[-1].split("```")[0].strip()

        try:
            patch_data = json.loads(raw_text)
        except Exception as e:
            # Fallback if JSON decode fails
            raise ValueError(f"RemediationAgent received malformed JSON from LLM: {raw_text}") from e

        original_snippet = patch_data.get("original_snippet", "").strip()
        replacement_snippet = patch_data.get("replacement_snippet", "").strip()

        # Dry-run patch application and syntax validation
        success, patched_code, msg = apply_snippet_patch(
            file_content=file_content,
            original_snippet=original_snippet,
            replacement_snippet=replacement_snippet
        )

        if not success:
            patch_data["validation_status"] = "FAILED"
            patch_data["validation_error"] = msg
            patch_data["diff_unified"] = ""
        else:
            diff_str = generate_unified_diff(
                original_content=file_content,
                modified_content=patched_code,
                filepath=target_file_path
            )
            patch_data["validation_status"] = "PASSED"
            patch_data["diff_unified"] = diff_str
            patch_data["patched_code"] = patched_code

        return patch_data
