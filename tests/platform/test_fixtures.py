import os
import shutil
import subprocess
import sys

import pytest

from src.repair.evaluation_cases import held_out_cases, write_acceptance
from src.repair.fixtures import cases, materialize


@pytest.mark.parametrize("case", list(cases()) + list(held_out_cases()), ids=lambda c: c["id"])
def test_authored_fixture_fails_then_known_fix_passes(case, tmp_path):
    materialize(case, tmp_path)
    if case["language"] == "node":
        node = shutil.which("node")
        if not node:
            pytest.skip("Node required for authored JavaScript fixture validation")
        command = [node, "--test", "tests/regression.test.js"]
        source = tmp_path / "src/app.js"
    else:
        command = [sys.executable, "-m", "pytest", "tests/test_regression.py", "-q", "-p", "no:cacheprovider"]
        source = tmp_path / "src/app.py"
    env = {**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    # These fixtures are trusted authored code; agent-generated code uses Podman exclusively.
    before = subprocess.run(command, cwd=tmp_path, capture_output=True, env=env, timeout=20, check=False)
    assert before.returncode == 1, before.stdout.decode(errors="replace")
    source.write_text(case["fixed"], encoding="utf-8")
    after = subprocess.run(command, cwd=tmp_path, capture_output=True, env=env, timeout=20, check=False)
    assert after.returncode == 0, after.stdout.decode(errors="replace")
    if case.get('hidden'):
        private_command = write_acceptance(case, tmp_path)
        private_command[0] = sys.executable if case['language'] == 'python' else node
        private_result = subprocess.run(private_command, cwd=tmp_path, capture_output=True, env=env, timeout=20, check=False)
        assert private_result.returncode == 0, private_result.stdout.decode(errors='replace')
