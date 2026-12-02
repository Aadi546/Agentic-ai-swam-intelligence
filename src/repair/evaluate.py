"""Run reproducible, unpublished evaluations against authored fixtures.

Never grants publication permissions. Reports measured outcomes only. Each mode
has the same three-candidate / twenty-call ceiling and deterministic verifier.
"""
import argparse
import json
import os
import shutil
import time
from pathlib import Path

from .evaluation_cases import held_out_cases, write_acceptance
from .fixtures import cases, materialize
from .models import Contract, Package, Repair, RepositoryProfile, Reproduction
from .runtime import apply_edits, changes
from .service import RepairService


class BaselineProposal(Contract):
    reproduction: Reproduction
    repair: Repair
    explanation: str


def run_case(case, directory, mode, python_image, node_image):
    directory = Path(directory)
    source = directory / "fixture"
    materialize(case, source)
    language = case["language"]
    command = ["python", "-m", "pytest", "tests"] if language == "python" else ["npm", "test"]
    package = Package(language=language, image=python_image if language == "python" else node_image,
                      checks=[command], test_paths=["tests"])
    profile = RepositoryProfile(full_name="evaluation/fixture", installation_id=1, enabled=True,
                                cloud_allowed=True, allowed_paths=["src", "tests"], packages=[package])

    class FixtureGitHub:
        def __init__(self, installation):
            pass

        def snapshot(self, repo, sha, destination):
            shutil.copytree(source, destination)

        def failure_logs(self, repo, run_id):
            return "The authored regression test fails. " + case["summary"]

    service = RepairService(directory / "state", github_factory=FixtureGitHub, workflow_version=2 if mode == "team" else 1,
                           semantic=os.getenv('REPAIR_SEMANTIC_SEARCH') == 'true')
    service.store.save_profile(profile)
    incident = service.store.enqueue(profile.full_name, "a" * 40, "ci", "evaluation", {"summary": case["summary"], "run_id": 1})
    service.store.update(incident["id"], model_call_limit=32, max_candidates=4)
    started = time.monotonic()
    selected_files = None
    if mode in ("multi", "v1", "team"):
        service.work_once()
        outcome = service.store.incident(incident["id"])
        resolved = outcome["status"] == "AWAITING_APPROVAL"
        if resolved:
            selected_files = outcome["candidate"]["files"]
    else:
        # Baselines receive the identical fixture source. RAG additionally receives
        # indexed repository evidence; held-out solutions are never supplied.
        context = {"objective": case["summary"], "source": {p.relative_to(source).as_posix(): p.read_text()
                   for p in source.rglob("*") if p.is_file()}}
        if mode == "rag":
            service.index.build(profile.full_name, incident["sha"], source)
            context["evidence"] = service.index.search(profile.full_name, incident["sha"], [case["summary"]])
        resolved = False
        try:
            for attempt in range(4):
                proposal = service.gateway.ask(incident["id"], profile, "single repair agent", context, BaselineProposal)
                candidate = directory / f"candidate-{attempt}"
                shutil.copytree(source, candidate)
                # Use the fixed trusted test command in all baseline trials.
                apply_edits(candidate, proposal.reproduction.edits, profile, tests_only=True)
                before = service.runner.execute(candidate, package, command)
                if before.code != 1 or proposal.reproduction.failure_marker not in before.output:
                    context["feedback"] = before.model_dump()
                    continue
                apply_edits(candidate, proposal.repair.edits, profile, source_only=True)
                changes(source, candidate)
                after = service.runner.execute(candidate, package, command)
                if after.code == 0:
                    resolved = True
                    selected_files = changes(source, candidate)[0]
                    break
                context["feedback"] = after.model_dump()
            service.store.update(incident["id"], status="VERIFIED" if resolved else "NEEDS_HUMAN")
        except Exception as exc:  # noqa: BLE001 -- report failed trials rather than dropping observations
            service.store.update(incident["id"], status="BLOCKED", reason=str(exc))
        outcome = service.store.incident(incident["id"])
    held_out_passed = None
    if selected_files is not None and case.get("hidden"):
        acceptance = directory / "private-validation"
        shutil.copytree(source, acceptance)
        for path, content in selected_files.items():
            file = acceptance / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(content, encoding="utf-8")
        acceptance_command = write_acceptance(case, acceptance)
        held_out_passed = service.runner.execute(acceptance, package, acceptance_command).code == 0
    return {"case": case["id"], "split": case["split"], "language": language, "mode": mode,
            "verified": resolved, "status": outcome["status"], "model_calls": outcome["model_calls"],
            "held_out_passed": held_out_passed, "regression_detected": resolved and held_out_passed is False,
            "review_rejections": sum(e['kind'] == 'candidate reviewer' and e['body'].get('decision') != 'accept' for e in service.store.events(incident['id'])),
            "input_tokens": outcome.get("input_tokens", 0), "output_tokens": outcome.get("output_tokens", 0),
            "elapsed_seconds": round(time.monotonic() - started, 3), "reason": outcome.get("reason")}


def main():
    from dotenv import load_dotenv
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, help="New evaluation directory")
    parser.add_argument("--split", choices=["development", "held_out"], default="held_out")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--modes", nargs="+", choices=["single", "rag", "multi", "v1", "team"], default=["rag", "v1", "team"])
    parser.add_argument("--corpus", choices=["distinct", "legacy"], default="distinct")
    parser.add_argument("--python-image", default="localhost/repair-python:approved")
    parser.add_argument("--node-image", default="localhost/repair-node:approved")
    args = parser.parse_args()
    root = Path(args.output)
    root.mkdir(parents=True, exist_ok=False)
    rows = []
    for case in held_out_cases() if args.corpus == "distinct" else cases():
        if case["split"] != args.split:
            continue
        for repeat in range(args.repeats):
            for mode in args.modes:
                path = root / f"{case['id']}-{repeat}-{mode}"
                row = run_case(case, path, mode, args.python_image, args.node_image)
                rows.append(row)
                (root / "results.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
                print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
