"""Live local smoke checks. Does not contact GitHub or publish changes."""
import argparse
import json
import shutil
import tempfile
from pathlib import Path

from dotenv import load_dotenv

from .agents import ModelGateway
from .demo import toggle
from .local_setup import configure_path
from .models import Diagnosis, Package, RepositoryProfile
from .runtime import PodmanRunner
from .store import Store


def verify(model=False):
    root = Path(__file__).resolve().parents[2]
    configure_path()
    load_dotenv(root / ".env")
    results = {}
    runner = PodmanRunner()
    for language in ("python", "node"):
        package = Package(language=language, image=f"localhost/repair-{language}:approved", test_paths=["tests"],
                          checks=[["python", "-m", "pytest", "tests", "-q"]] if language == "python" else [["npm", "test"]])
        with tempfile.TemporaryDirectory(prefix="repair-readiness-") as directory:
            source = Path(directory) / "app"
            shutil.copytree(root / "demos" / f"{language}-service", source)
            healthy = runner.execute(source, package, package.checks[0])
            toggle(language, source, True)
            faulty = runner.execute(source, package, package.checks[0])
            toggle(language, source, False)
            restored = runner.execute(source, package, package.checks[0])
            results[language] = {"healthy_exit": healthy.code, "injected_exit": faulty.code, "restored_exit": restored.code}
            if (healthy.code, faulty.code, restored.code) != (0, 1, 0):
                raise RuntimeError(json.dumps({language: results[language], "healthy": healthy.output, "faulty": faulty.output, "restored": restored.output}))
    if model:
        store = Store(root / "data/repair/readiness.sqlite")
        incident = store.enqueue("local/readiness", "a" * 40, "manual", __import__('uuid').uuid4().hex, {})
        profile = RepositoryProfile(full_name="local/readiness", installation_id=1, allowed_paths=["src"],
            packages=[Package(language="python", image="local", checks=[["pytest"]], test_paths=["tests"])])
        response = ModelGateway(store).ask(incident["id"], profile, "readiness checker",
            {"request": "This is a connectivity check, not a software incident. Return classification unsupported, summary Local model is reachable, queries [], evidence []."}, Diagnosis)
        results["model"] = {"structured_response": True, "classification": response.classification}
    (root / "data/repair/readiness.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", action="store_true")
    print(json.dumps(verify(parser.parse_args().model), indent=2))
