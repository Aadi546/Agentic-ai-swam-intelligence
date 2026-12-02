"""Repository-safe edits and container-only language execution."""
import ast
import difflib
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from .models import Execution, safe_path

SOURCE = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".cpp", ".cc", ".cxx", ".c", ".h", ".hpp"}
PROTECTED = {"package.json", "package-lock.json", "pyproject.toml", "requirements.txt", "uv.lock", "Dockerfile"}


def target(root, path):
    safe_path(path)
    resolved = (Path(root) / path).resolve()
    if not resolved.is_relative_to(Path(root).resolve()) or resolved.is_symlink():
        raise ValueError("Path escapes repository")
    return resolved


def permitted(profile, path):
    safe_path(path)
    return any(prefix == "." or path == prefix or path.startswith(prefix.rstrip('/') + '/') for prefix in profile.allowed_paths)


def is_test(profile, path):
    for package in profile.packages:
        for prefix in package.test_paths:
            full = (Path(package.path) / prefix).as_posix()
            if path == full or path.startswith(full.rstrip('/') + '/'):
                return True
    return False


def apply_edits(root, edits, profile, tests_only=False, source_only=False):
    seen = set()
    for edit in edits:
        path = edit.path
        config = profile.policy_version >= 3 and path in {p for package in profile.packages for p in package.configuration_paths}
        if path in seen or not permitted(profile, path) or (Path(path).suffix not in SOURCE and not config) or Path(path).name in PROTECTED:
            raise ValueError("Protected, duplicate, or unsupported edit: " + path)
        seen.add(path)
        if tests_only and not is_test(profile, path):
            raise ValueError("Reproducer may edit tests only")
        if source_only and is_test(profile, path):
            raise ValueError("Repair author cannot weaken reproduction tests")
        file = target(root, path)
        content = file.read_text(encoding="utf-8") if file.exists() else None
        if tests_only and content is not None:
            raise ValueError("Reproducer must add new tests without changing existing tests")
        if edit.before is None:
            if content is not None:
                raise ValueError("New file already exists")
            updated = edit.after
        else:
            if not edit.before or content is None or content.count(edit.before) != 1:
                raise ValueError("Edit must match exactly once")
            updated = content.replace(edit.before, edit.after, 1)
        if Path(path).suffix == ".py":
            ast.parse(updated)
        if config:
            if Path(path).suffix == '.json':
                import json
                json.loads(updated)
            elif Path(path).suffix == '.toml':
                import tomllib
                tomllib.loads(updated)
            else:
                raise ValueError('Only JSON/TOML application configuration is currently validated')
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(updated, encoding="utf-8")


def changes(baseline, candidate, configuration_paths=()):
    files, diff = {}, []
    for file in sorted(Path(candidate).rglob("*")):
        if not file.is_file() or (file.suffix not in SOURCE and file.relative_to(candidate).as_posix() not in configuration_paths):
            continue
        path = file.relative_to(candidate).as_posix()
        original = Path(baseline) / path
        before = original.read_text(encoding="utf-8") if original.exists() else ""
        after = file.read_text(encoding="utf-8")
        if before != after:
            files[path] = after
            diff.extend(difflib.unified_diff(before.splitlines(True), after.splitlines(True), fromfile="a/" + path, tofile="b/" + path))
    text = "".join(diff)
    count = sum(line.startswith(("+", "-")) and not line.startswith(("+++", "---")) for line in text.splitlines())
    if not files or len(files) > 5 or count > 300:
        raise ValueError("Candidate exceeds scope or has no changes")
    return files, text


class PodmanRunner:
    def __init__(self, timeout=120):
        self.timeout = timeout

    def execute(self, root, package, command):
        if not shutil.which("podman"):
            raise RuntimeError("Podman unavailable; host execution is disabled")
        if not command or len(command) > 50 or sum(map(len, command)) > 4000:
            raise ValueError("Invalid command")
        name = "repair-" + uuid.uuid4().hex
        # Copy into a container-owned filesystem. Tests cannot modify host artifacts.
        common = ["--network=none", "--cap-drop=all", "--security-opt=no-new-privileges", "--memory=1g", "--cpus=1", "--pids-limit=128", "--user=65534:65534"]
        created = False
        try:
            effective_command = command
            if package.prepared:
                import json
                effective_command = ['python3', '/opt/sre/run_check.py', json.dumps(package.model_dump()), json.dumps(command)]
            subprocess.run(["podman", "create", "--pull=never", "--name", name, *common,
                            "--workdir", "/workspace" + ("/" + package.path if package.path != "." else ""),
                           "--env", "HOME=/tmp", "--env", "CI=true", package.image, *effective_command],
                           capture_output=True, check=True, timeout=30)
            created = True
            subprocess.run(["podman", "cp", "--archive=true", str(Path(root).resolve()) + "/.", name + (":/input" if package.prepared else ":/workspace")], capture_output=True, check=True, timeout=30)
            # Only the copied working directory is writable by the unprivileged test process.
            result = subprocess.run(["podman", "start", "--attach", name], capture_output=True, timeout=self.timeout, check=False)
            inspected = subprocess.run(["podman", "inspect", "--format", "{{.State.ExitCode}}", name], capture_output=True, text=True, check=True, timeout=10)
            output = (result.stdout + result.stderr).decode("utf-8", errors="replace")[-30000:]
            return Execution(command=command, code=int(inspected.stdout.strip()), output=redact(output))
        except subprocess.TimeoutExpired:
            return Execution(command=command, code=-1, output="Container execution timed out")
        except subprocess.CalledProcessError as exc:
            raise RuntimeError("Container setup failed; verify the prebuilt image and Podman machine") from exc
        finally:
            if created:
                subprocess.run(["podman", "rm", "--force", name], capture_output=True, timeout=30, check=False)

    def checks(self, root, profile):
        return [self.execute(root, package, cmd).model_dump() for package in profile.packages for cmd in package.checks]


def redact(text):
    text = re.sub(r"(?i)(authorization\s*[:=]\s*|api[_-]?key\s*[:=]\s*|token\s*[:=]\s*)(\S+)", r"\1[REDACTED]", text)
    return re.sub(r"(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+|AIza[A-Za-z0-9_-]{25,})", "[REDACTED]", text)


def detect(root):
    """Suggestions only. Runtime commands must be approved through onboarding."""
    suggestions = []
    for path in sorted(Path(root).rglob("*")):
        if any(p in ("node_modules", ".git", ".venv", "vendor") for p in path.parts):
            continue
        if path.name in ("pyproject.toml", "requirements.txt", "package.json"):
            suggestions.append({"path": path.parent.relative_to(root).as_posix(), "language": "node" if path.name == "package.json" else "python", "manifest": path.name})
    return suggestions
