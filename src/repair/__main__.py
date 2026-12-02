import argparse
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv

from .runtime import detect
from .service import RepairService
from .store import worker_lock


def main():
    from .local_setup import configure_path
    configure_path()
    load_dotenv()
    parser = argparse.ArgumentParser(description="GitHub repository repair platform")
    parser.add_argument("command", choices=["run", "api", "worker", "collector", "register", "inspect", "doctor"])
    parser.add_argument("--profile")
    parser.add_argument("--directory", default=os.getenv("REPAIR_DATA_DIR", "data/repair"))
    parser.add_argument("--path", default=".")
    args = parser.parse_args()
    if args.command == "run":
        from .launch import launch
        launch()
        return
    if args.command == "api":
        import uvicorn

        from .api import create_app
        if not os.getenv("REPAIR_API_TOKEN"):
            parser.error("Set REPAIR_API_TOKEN before starting the API")
        uvicorn.run(create_app(args.directory), host="127.0.0.1", port=8000)
        return
    if args.command == "inspect":
        print(json.dumps(detect(Path(args.path).resolve()), indent=2))
        return
    if args.command == "doctor":
        import shutil
        print(json.dumps({"podman": bool(shutil.which("podman")), "github_app_id": bool(os.getenv("GITHUB_APP_ID")),
                          "private_key_file": Path(os.getenv("GITHUB_APP_PRIVATE_KEY_PATH", "missing")).is_file(),
                          "api_token": bool(os.getenv("REPAIR_API_TOKEN")), "model_provider": os.getenv("REPAIR_MODEL_PROVIDER", "ollama")}, indent=2))
        return
    service = RepairService(args.directory, semantic=os.getenv("REPAIR_SEMANTIC_SEARCH") == "true")
    if args.command == "collector":
        from .monitor import RuntimeMonitor
        with worker_lock(service.root / "collector.lock"):
            RuntimeMonitor(service).loop()
        return
    if args.command == "register":
        from .models import RepositoryProfile
        if not args.profile:
            parser.error("--profile is required")
        profile = RepositoryProfile.model_validate_json(Path(args.profile).read_text(encoding="utf-8"))
        # Confirm access before saving an execution-enabled profile.
        gh = service.source_for(profile)
        if profile.source == "github":
            metadata = gh.request("GET", "/repos/" + profile.full_name).json()
            if metadata["private"] and profile.publication_enabled and not profile.ci_spending_confirmed:
                parser.error("Private repository publication requires CI spending confirmation")
        else:
            gh.head(profile)
        service.store.save_profile(profile)
        print("Registered", profile.full_name)
        return
    with worker_lock(service.root / "worker.lock"):
        service.store.recover()
        from .analysis import RepositoryAnalyser
        analyser = RepositoryAnalyser(service)
        last_poll = 0
        clients = {}
        while True:
            analyser.poll()
            for profile in service.store.profiles():
                if not profile.enabled or profile.source != "github" or service.store.repository_archived(profile.full_name):
                    continue
                gh = clients.setdefault(profile.installation_id, service.github_factory(profile.installation_id))
                try:
                    if time.time() < gh.retry_at:
                        continue
                    if time.monotonic() - last_poll < 60 and not service.store.get("reconcile:" + profile.full_name):
                        continue
                    gh.poll(profile, service.store)
                    service.store.put("reconcile:" + profile.full_name, False)
                    for incident in service.store.incidents():
                        if incident["repo"] != profile.full_name or incident["status"] != "PR_OPEN":
                            continue
                        publication = incident["publication"]
                        pr = gh.request("GET", f"/repos/{profile.full_name}/pulls/{publication['number']}").json()
                        runs = gh.request("GET", f"/repos/{profile.full_name}/actions/runs", params={"head_sha": pr["head"]["sha"], "per_page": 100}).json()["workflow_runs"]
                        service.store.update(incident["id"], remote_ci=[{"name": r["name"], "status": r["status"], "conclusion": r.get("conclusion")} for r in runs],
                                             branch_changed=pr["head"]["sha"] != publication["sha"])
                        if pr.get("merged_at"):
                            service.store.update(incident["id"], status="MERGED", merge_sha=pr.get("merge_commit_sha"))
                        elif pr["state"] == "closed":
                            service.store.update(incident["id"], status="PR_CLOSED")
                    for incident in service.store.incidents():
                        if incident["repo"] == profile.full_name and incident["status"] == "MERGED" and profile.workflows:
                            runs = gh.request("GET", f"/repos/{profile.full_name}/actions/runs", params={"head_sha": incident["merge_sha"], "per_page": 100}).json()["workflow_runs"]
                            latest = {}
                            for run in sorted(runs, key=lambda r: r["id"], reverse=True):
                                latest.setdefault(run["name"], run)
                            if all(name in latest and latest[name].get("conclusion") == "success" for name in profile.workflows):
                                service.store.update(incident["id"], status="POST_MERGE_VERIFIED")
                except Exception as exc:  # noqa: BLE001 -- keep other repositories running; persist failure
                    from .runtime import redact
                    service.store.put("github_error:" + profile.full_name, redact(str(exc)))
            if time.monotonic() - last_poll >= 60:
                last_poll = time.monotonic()
            service.resume_decisions()
            imported = analyser.work_once()
            repaired = service.work_once()
            if not imported and not repaired:
                time.sleep(2)


if __name__ == "__main__":
    main()
