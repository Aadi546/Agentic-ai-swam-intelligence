"""Prepare disposable, versioned demo repositories without changing original demos."""
import shutil
import subprocess
from pathlib import Path

from .demo import toggle
from .models import Package, RepositoryProfile


def prepare_demo(service, language, faulty=True):
    if language not in ("python", "node"):
        raise ValueError("Choose python or node")
    root = service.root / "demo-repos" / language
    if not (root / ".git").exists():
        if root.exists() and any(root.iterdir()):
            raise ValueError("Demo location is nonempty and is not a Git repository")
        shutil.copytree(Path(__file__).resolve().parents[2] / "demos" / f"{language}-service", root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        (root / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n", encoding="utf-8")
        git(root, "init", "-b", "main")
        git(root, "add", ".")
        git(root, "-c", "user.name=SRE Demo", "-c", "user.email=demo@localhost", "commit", "-m", "Healthy service with behavioral regression tests")
    from .local_repository import LocalRepository
    profile = RepositoryProfile(source="local", full_name=f"local/{language}-service", local_root=str(root), installation_id=1,
        enabled=True, allowed_paths=["src", "tests"], service_command=["python", "src/service.py"] if language == "python" else ["node", "src/service.js"],
        service_port=9001 if language == "python" else 9002, host_port=9001 if language == "python" else 9002,
        packages=[Package(language=language, image=f"localhost/repair-{language}:approved", test_paths=["tests"],
            checks=[["python", "-m", "pytest", "tests", "-q"]] if language == "python" else [["npm", "test"]])])
    source = LocalRepository(profile)
    source.head(profile)  # Refuse dirty tracked code; never overwrite a human repair.
    file = root / "src" / ("service.py" if language == "python" else "service.js")
    broken = "    rate = tax_rate\n" if language == "python" else "  return stock[sku];"
    is_broken = broken in file.read_text(encoding="utf-8")
    if faulty != is_broken:
        toggle(language, root, faulty)
        git(root, "add", "src")
        git(root, "-c", "user.name=SRE Demo", "-c", "user.email=demo@localhost", "commit", "-m",
            "Introduce reproducible service failure" if faulty else "Restore healthy demonstration behavior")
    service.store.save_profile(profile)
    return profile


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True, timeout=30)
