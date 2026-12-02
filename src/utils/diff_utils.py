"""
Diff and patch manipulation utilities.
Provides AST syntax verification, search-and-replace patching, and unified diff formatting.
"""
import ast
import difflib
from typing import Tuple

def validate_python_syntax(code_str: str) -> Tuple[bool, str]:
    """
    Validates Python syntax using the built-in abstract syntax tree parser.
    Returns (True, "") if valid, or (False, error_message) if invalid.
    """
    try:
        ast.parse(code_str)
        return True, ""
    except SyntaxError as e:
        return False, f"SyntaxError at line {e.lineno}: {e.msg}"

def generate_unified_diff(
    original_content: str,
    modified_content: str,
    filepath: str = "target_file.py"
) -> str:
    """Generates a standard unified diff between original and modified file strings."""
    original_lines = original_content.splitlines(keepends=True)
    modified_lines = modified_content.splitlines(keepends=True)
    
    diff = difflib.unified_diff(
        original_lines,
        modified_lines,
        fromfile=f"a/{filepath}",
        tofile=f"b/{filepath}",
        n=3
    )
    return "".join(diff)

def apply_snippet_patch(
    file_content: str,
    original_snippet: str,
    replacement_snippet: str
) -> Tuple[bool, str, str]:
    """
    Applies search-and-replace patch to file content.
    Returns (success: bool, patched_content: str, message: str).
    """
    # Normalize line endings
    file_norm = file_content.replace("\r\n", "\n")
    search_norm = original_snippet.replace("\r\n", "\n").strip()
    replace_norm = replacement_snippet.replace("\r\n", "\n").strip()

    if search_norm not in file_norm:
        return False, file_content, "Original snippet not found in target file."

    # Perform single-occurrence replacement
    patched = file_norm.replace(search_norm, replace_norm, 1)

    # Validate syntax of resulting file
    valid, err_msg = validate_python_syntax(patched)
    if not valid:
        return False, file_content, f"Patch introduced invalid syntax: {err_msg}"

    return True, patched, "Patch applied cleanly and passed AST syntax validation."
