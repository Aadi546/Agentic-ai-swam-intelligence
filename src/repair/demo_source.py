"""Trusted local demonstration snapshots; no GitHub credentials or publication."""
import hashlib
import shutil
import tempfile
from pathlib import Path

from .demo import toggle


class DemoSource:
    def __init__(self, profile):
        if profile.full_name not in ("demo/python-service", "demo/node-service"):
            raise ValueError("Unknown built-in demo")
        self.language = "python" if "python" in profile.full_name else "node"
        self.root = Path(__file__).resolve().parents[2] / "demos" / f"{self.language}-service"

    def snapshot(self, repo, sha, destination):
        shutil.copytree(self.root, destination)
        toggle(self.language, destination, True)
        if self.hash_tree(destination) != sha:
            raise ValueError("Demo files changed; queue a new demonstration")

    @staticmethod
    def hash_tree(root):
        digest = hashlib.sha1(usedforsecurity=False)
        for file in sorted(Path(root).rglob("*")):
            if file.is_file():
                digest.update(file.relative_to(root).as_posix().encode())
                digest.update(file.read_bytes())
        return digest.hexdigest()

    def head(self, profile):
        with tempfile.TemporaryDirectory(prefix="repair-demo-") as directory:
            destination = Path(directory) / "source"
            shutil.copytree(self.root, destination)
            toggle(self.language, destination, True)
            return self.hash_tree(destination)
