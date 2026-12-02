"""Read immutable local Git snapshots and publish branches without editing checkout."""
import io
import os
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path


class LocalRepository:
    def __init__(self, profile):
        self.root = Path(profile.local_root).resolve()
        result = self.git("rev-parse", "--show-toplevel").strip()
        if Path(result).resolve() != self.root:
            raise ValueError("Register the exact Git repository root")

    def git(self, *arguments, input=None, env=None, binary=False):
        result = subprocess.run(["git", "-C", str(self.root), *arguments], input=input,
            capture_output=True, text=not binary, encoding=None if binary else 'utf-8', check=True, timeout=30, env=env)
        return result.stdout

    def head(self, profile):
        if self.git("status", "--porcelain", "--untracked-files=no").strip():
            raise ValueError("Commit tracked source changes before registering a deployment")
        return self.git("rev-parse", "HEAD").strip()

    def snapshot(self, repo, sha, destination):
        if not re.fullmatch(r"[a-f0-9]{40}", sha):
            raise ValueError("Expected a full commit SHA")
        data = self.git("archive", "--format=zip", sha, binary=True)
        root = Path(destination).resolve()
        root.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if len(archive.infolist()) > 10000 or sum(x.file_size for x in archive.infolist()) > 100_000_000:
                raise ValueError("Repository snapshot exceeds limits")
            for item in archive.infolist():
                path = root / item.filename
                if not path.resolve().is_relative_to(root) or "\\" in item.filename or ":" in item.filename:
                    raise ValueError("Unsafe archive path")
                if (item.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("Repository symlinks are not supported")
                if item.is_dir():
                    path.mkdir(parents=True, exist_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(archive.read(item))

    def history(self, query=""):
        args = ["log", "-8", "--format=%H %s", "--no-renames", "-p", "--max-count=8"]
        return self.git(*args)[-24000:]

    def inspect(self, commit):
        if not re.fullmatch(r"[a-f0-9]{40}", commit):
            raise ValueError("Expected a full commit SHA")
        return self.git("show", "--format=fuller", "--no-renames", commit, "--")[:16000]

    def publish(self, profile, incident, candidate):
        base = candidate["base_sha"]
        if self.head(profile) != base:
            raise ValueError("Baseline changed; new verification and approval required")
        branch = "agent/fix/" + incident["id"]
        with tempfile.TemporaryDirectory(prefix="repair-index-") as directory:
            env = {**os.environ, "GIT_INDEX_FILE": str(Path(directory) / "index"),
                   "GIT_AUTHOR_NAME": "Repository Repair", "GIT_AUTHOR_EMAIL": "repair@localhost",
                   "GIT_COMMITTER_NAME": "Repository Repair", "GIT_COMMITTER_EMAIL": "repair@localhost"}
            self.git("read-tree", base, env=env)
            for path, content in candidate["files"].items():
                from .models import safe_path
                safe_path(path)
                blob = self.git("hash-object", "-w", "--stdin", input=content, env=env).strip()
                original = self.git("ls-tree", base, "--", path).strip()
                mode = original.split()[0] if original else "100644"
                self.git("update-index", "--add", "--cacheinfo", mode + ',' + blob + ',' + path, env=env)
            tree = self.git("write-tree", env=env).strip()
            ref = "refs/heads/" + branch
            existing = subprocess.run(["git", "-C", str(self.root), "rev-parse", "--verify", ref], capture_output=True, text=True, check=False)
            if existing.returncode == 0:
                sha = existing.stdout.strip()
                if self.git("rev-parse", sha + "^{tree}").strip() != tree or self.git("rev-list", "--parents", "-n", "1", sha).split()[1:] != [base]:
                    raise ValueError("Existing repair branch has human changes")
            else:
                sha = self.git("commit-tree", tree, "-p", base, input="Verified repair\n\n" + candidate["hash"], env=env).strip()
                self.git("update-ref", ref, sha, "0" * 40, env=env)
        return {"branch": branch, "sha": sha, "local": True}
