"""Run a real local-model/container demonstration without GitHub credentials."""
import argparse
import json
import os

from dotenv import load_dotenv

from .local_setup import configure_path
from .models import Package, RepositoryProfile
from .service import RepairService
from .store import worker_lock


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("language", choices=["python", "node"])
    args = parser.parse_args()
    configure_path()
    load_dotenv()
    service = RepairService(os.getenv("REPAIR_DATA_DIR", "data/repair"))
    language = args.language
    profile = RepositoryProfile(source="demo", full_name=f"demo/{language}-service", installation_id=1, enabled=True,
        allowed_paths=["src", "tests"], packages=[Package(language=language, image=f"localhost/repair-{language}:approved",
        test_paths=["tests"], checks=[["python", "-m", "pytest", "tests", "-q"]] if language == "python" else [["npm", "test"]])])
    service.store.save_profile(profile)
    summary = ("Guest checkout without tax_rate must return the original subtotal. Preserve explicit tax and invalid-input validation."
               if language == "python" else "Missing SKUs must report zero inventory. Preserve existing inventory values.")
    item = service.store.enqueue(profile.full_name, service.source_for(profile).head(profile), "demo",
                                 __import__('uuid').uuid4().hex, {"summary": summary})
    print("Starting real rehearsal:", item["id"], flush=True)
    with worker_lock(service.root / "worker.lock"):
        while service.store.incident(item["id"])["status"] == "QUEUED":
            if not service.work_once():
                break
    result = service.store.incident(item["id"])
    print(json.dumps({key: result.get(key) for key in ("id", "status", "reason", "model_calls", "attempts", "input_tokens", "output_tokens")}, indent=2), flush=True)
    if result["status"] != "AWAITING_APPROVAL":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
