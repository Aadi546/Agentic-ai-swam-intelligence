"""
Agent 5: Verification Agent.
Dispatches candidate patches to the sandbox runner and returns structured verification results.
"""
from typing import Dict, Any, Optional
from src.sandbox.subprocess_runner import IsolatedSubprocessRunner

class VerificationAgent:
    """
    Executes patches in an isolated test harness and reports verification metrics.
    """
    def __init__(self, target_dir: str = "target_app", timeout_seconds: int = 30):
        self.runner = IsolatedSubprocessRunner(target_dir=target_dir, timeout_seconds=timeout_seconds)

    def verify_patch(
        self,
        patch: Dict[str, Any],
        test_file: str = "tests/test_service.py",
        specific_test: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Runs candidate patch through sandbox test execution.
        """
        target_test = f"{test_file}::{specific_test}" if specific_test else test_file
        results = self.runner.test_patch(patch=patch, test_file=target_test)
        
        # Format structured verification result
        return {
            "passed": results["passed"],
            "exit_code": results["exit_code"],
            "stdout": results["stdout"][-500:] if results["stdout"] else "",
            "stderr": results["stderr"][-500:] if results["stderr"] else "",
            "failed_tests": results["failed_tests"],
            "summary": "ALL_TESTS_PASSED" if results["passed"] else f"TESTS_FAILED ({len(results['failed_tests'])} failures)"
        }
