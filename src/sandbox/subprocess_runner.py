"""
Isolated Subprocess Sandbox Runner.
Clones target application files to an ephemeral temporary directory,
applies the patch, and executes pytest in isolation without touching host master files.
"""
import os
import shutil
import subprocess
import tempfile
from typing import Dict, Any, List
from src.utils.diff_utils import apply_snippet_patch

class IsolatedSubprocessRunner:
    """
    Executes test suites inside an isolated ephemeral filesystem worktree.
    Guarantees that unverified patches never touch or corrupt the main project repository.
    """
    def __init__(self, target_dir: str = "target_app", timeout_seconds: int = 30):
        self.target_dir = os.path.abspath(target_dir)
        self.timeout_seconds = timeout_seconds

    def test_patch(
        self,
        patch: Dict[str, Any],
        test_file: str = "tests/test_service.py"
    ) -> Dict[str, Any]:
        """
        1. Creates temporary directory.
        2. Copies target_app code and tests.
        3. Applies patch to target file inside the temporary sandbox.
        4. Runs pytest in subprocess.
        5. Cleans up temporary directory.
        """
        temp_worktree = tempfile.mkdtemp(prefix="sre_sandbox_")
        try:
            # Copy target application into sandbox
            sandbox_target_dir = os.path.join(temp_worktree, "target_app")
            shutil.copytree(self.target_dir, sandbox_target_dir)

            # Apply patch to target file inside sandbox
            rel_target = os.path.relpath(patch["target_file"], "target_app")
            sandbox_file_path = os.path.join(sandbox_target_dir, rel_target)
            
            if not os.path.exists(sandbox_file_path):
                # Fallback if target_file already includes 'target_app'
                sandbox_file_path = os.path.join(temp_worktree, patch["target_file"])

            with open(sandbox_file_path, "r", encoding="utf-8") as f:
                content = f.read()

            success, patched_content, msg = apply_snippet_patch(
                file_content=content,
                original_snippet=patch["original_snippet"],
                replacement_snippet=patch["replacement_snippet"]
            )

            if not success:
                return {
                    "passed": False,
                    "exit_code": 1,
                    "stdout": "",
                    "stderr": f"Sandbox failed to apply patch: {msg}",
                    "failed_tests": ["patch_application_failure"]
                }

            with open(sandbox_file_path, "w", encoding="utf-8") as f:
                f.write(patched_content)

            # Execute pytest inside isolated temporary directory
            cmd = [
                "python",
                "-m",
                "pytest",
                f"target_app/{test_file}",
                "-v"
            ]
            
            result = subprocess.run(
                cmd,
                cwd=temp_worktree,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                env={**os.environ, "PYTHONPATH": temp_worktree}
            )

            passed = result.returncode == 0
            failed_tests: List[str] = []
            
            # Extract names of failed tests if any
            for line in result.stdout.splitlines():
                if "FAILED" in line:
                    failed_tests.append(line.strip())

            return {
                "passed": passed,
                "exit_code": result.returncode,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "failed_tests": failed_tests
            }

        except subprocess.TimeoutExpired:
            return {
                "passed": False,
                "exit_code": -1,
                "stdout": "",
                "stderr": f"Execution timed out after {self.timeout_seconds} seconds.",
                "failed_tests": ["timeout_exceeded"]
            }
        except Exception as e:
            return {
                "passed": False,
                "exit_code": 1,
                "stdout": "",
                "stderr": str(e),
                "failed_tests": ["sandbox_runtime_error"]
            }
        finally:
            # Guaranteed cleanup of sandbox directory
            shutil.rmtree(temp_worktree, ignore_errors=True)
