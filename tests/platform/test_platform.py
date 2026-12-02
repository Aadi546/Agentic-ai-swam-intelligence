import asyncio
import hashlib
import hmac
import json
from pathlib import Path

import httpx
import pytest

from src.repair.api import create_app
from src.repair.github import valid_signature
from src.repair.models import (
    ApprovalDecision,
    Diagnosis,
    Edit,
    Execution,
    Package,
    Repair,
    RepositoryProfile,
    Reproduction,
    Review,
)
from src.repair.runtime import PodmanRunner, apply_edits, detect
from src.repair.service import RepairService
from src.repair.store import Store

SHA = "a" * 40


@pytest.fixture
def profile():
    return RepositoryProfile(full_name="owner/repo", installation_id=1, enabled=True,
        publication_enabled=True, ci_spending_confirmed=True, allowed_paths=["src", "tests"],
        packages=[Package(language="python", image="test-image", checks=[["python", "-m", "pytest", "tests"]], test_paths=["tests"])])


class FakeGitHub:
    current = SHA
    publications = 0

    def __init__(self, installation):
        pass

    def head(self, profile):
        return self.current

    def snapshot(self, repo, sha, destination):
        (destination / "src").mkdir(parents=True)
        (destination / "src/app.py").write_text("def divide(x):\n    return 10 / x\n")
        (destination / "tests").mkdir()

    def publish(self, profile, incident, candidate):
        type(self).publications += 1
        return {"number": 1, "url": "https://github.com/owner/repo/pull/1", "sha": "b" * 40, "branch": "agent/fix/" + incident["id"]}


class FakeGateway:
    calls = 0

    def ask(self, identifier, profile, role, context, schema):
        self.calls += 1
        if schema is Diagnosis:
            return Diagnosis(classification="application", summary="Zero division", queries=["divide"], evidence=["src/app.py:1"])
        if schema is Reproduction:
            return Reproduction(edits=[Edit(path="tests/test_regression.py", after="from src.app import divide\ndef test_zero():\n    assert divide(0) == 0\n")],
                                command=["python", "-m", "pytest", "tests/test_regression.py"], failure_marker="ZeroDivisionError", explanation="Zero input")
        if schema is Repair:
            return Repair(edits=[Edit(path="src/app.py", before="return 10 / x", after="return 10 / x if x else 0")], explanation="Handle zero input")
        return Review(accepted=True, explanation="Preserves normal division; regression covers zero")


class FakeRunner:
    def execute(self, root, package, command):
        fixed = "if x else" in (Path(root) / "src/app.py").read_text()
        return Execution(command=command, code=0 if fixed else 1, output="passed" if fixed else "ZeroDivisionError")

    def checks(self, root, profile):
        return [{"command": ["pytest"], "code": 0, "output": "passed"}]


@pytest.fixture
def service(tmp_path, profile):
    FakeGitHub.current = SHA
    FakeGitHub.publications = 0
    service = RepairService(tmp_path / "state", gateway=FakeGateway(), runner=FakeRunner(), github_factory=FakeGitHub, workflow_version=1)
    service.store.save_profile(profile)
    return service


def queued(service):
    return service.store.enqueue("owner/repo", SHA, "manual", "one", {"summary": "divide zero"})


def test_full_lifecycle_and_restart_exact_candidate(service):
    incident = queued(service)
    assert service.work_once()
    ready = service.store.incident(incident["id"])
    assert ready["status"] == "AWAITING_APPROVAL"
    assert FakeGitHub.publications == 0
    gateway = FakeGateway()
    restarted = RepairService(service.root, gateway=gateway, runner=FakeRunner(), github_factory=FakeGitHub)
    candidate = ready["candidate"]
    restarted.decide(incident["id"], ApprovalDecision(candidate_hash=candidate["hash"], base_sha=SHA, approved=True))
    restarted.resume_decisions()
    assert restarted.store.incident(incident["id"])["status"] == "PR_OPEN"
    assert gateway.calls == 0
    assert FakeGitHub.publications == 1
    restarted.resume_decisions()
    assert FakeGitHub.publications == 1


def test_rejection_never_publishes(service):
    item = queued(service)
    service.work_once()
    candidate = service.store.incident(item["id"])["candidate"]
    service.decide(item["id"], ApprovalDecision(candidate_hash=candidate["hash"], base_sha=SHA, approved=False))
    service.resume_decisions()
    assert service.store.incident(item["id"])["status"] == "REJECTED"
    assert not FakeGitHub.publications


def test_stale_default_branch_blocks_publication(service):
    item = queued(service)
    service.work_once()
    candidate = service.store.incident(item["id"])["candidate"]
    FakeGitHub.current = "c" * 40
    service.decide(item["id"], ApprovalDecision(candidate_hash=candidate["hash"], base_sha=SHA, approved=True))
    service.resume_decisions()
    assert service.store.incident(item["id"])["status"] == "STALE"
    assert not FakeGitHub.publications


def test_wrong_candidate_and_duplicate_decision(service):
    item = queued(service)
    service.work_once()
    with pytest.raises(ValueError):
        service.decide(item["id"], ApprovalDecision(candidate_hash="wrong", base_sha=SHA, approved=True))
    candidate = service.store.incident(item["id"])["candidate"]
    decision = ApprovalDecision(candidate_hash=candidate["hash"], base_sha=SHA, approved=False)
    service.decide(item["id"], decision)
    with pytest.raises(ValueError):
        service.decide(item["id"], decision)


def test_missing_sandbox_blocks_without_host_execution(service, monkeypatch):
    queued(service)
    monkeypatch.setattr("src.repair.runtime.shutil.which", lambda _: None)
    service.runner = PodmanRunner()
    service.work_once()
    assert service.store.incidents()[0]["status"] == "BLOCKED"
    assert "Podman unavailable" in service.store.incidents()[0]["reason"]


def test_node_lifecycle_uses_node_reproduction_and_checks(tmp_path):
    class NodeGitHub(FakeGitHub):
        def snapshot(self, repo, sha, destination):
            (destination / "src").mkdir(parents=True)
            (destination / "src/app.js").write_text("exports.divide = x => 10 / x;\n")
            (destination / "tests").mkdir()
    class NodeGateway(FakeGateway):
        def ask(self, identifier, profile, role, context, schema):
            if schema is Diagnosis:
                return Diagnosis(classification="application", summary="divide", evidence=["src/app.js:1"])
            if schema is Reproduction:
                return Reproduction(edits=[Edit(path="tests/zero.test.js", after="const assert = require('node:assert'); assert.equal(require('../src/app').divide(0), 0);")],
                    command=["npm", "test"], failure_marker="AssertionError", explanation="Zero")
            if schema is Repair:
                return Repair(edits=[Edit(path="src/app.js", before="10 / x", after="x ? 10 / x : 0")], explanation="Zero handling")
            return Review(accepted=True, explanation="Verified")
    class NodeRunner(FakeRunner):
        def execute(self, root, package, command):
            assert package.language == "node"
            assert command == ["npm", "test"]
            fixed = "x ?" in (Path(root) / "src/app.js").read_text()
            return Execution(command=command, code=0 if fixed else 1, output="passed" if fixed else "AssertionError")
    service = RepairService(tmp_path / "state", gateway=NodeGateway(), runner=NodeRunner(), github_factory=NodeGitHub, workflow_version=1)
    service.store.save_profile(RepositoryProfile(full_name="owner/repo", installation_id=1, enabled=True, allowed_paths=["src", "tests"],
        packages=[Package(language="node", image="node", checks=[["npm", "test"]], test_paths=["tests"])]))
    queued(service)
    service.work_once()
    assert service.store.incidents()[0]["status"] == "AWAITING_APPROVAL"


def test_existing_ci_failure_is_reused_without_changing_tests(service, monkeypatch):
    monkeypatch.setattr(FakeGitHub, "failure_logs", lambda self, repo, run: "ZeroDivisionError", raising=False)
    class ExistingRunner(FakeRunner):
        def checks(self, root, profile):
            return [self.execute(root, profile.packages[0], ["python", "-m", "pytest", "tests", "-q"]).model_dump()]
    service.runner = ExistingRunner()
    item = service.store.enqueue("owner/repo", SHA, "ci", "existing-ci", {"run_id": 1})
    service.work_once()
    result = service.store.incident(item["id"])
    assert result["status"] == "AWAITING_APPROVAL"
    assert list(result["candidate"]["files"]) == ["src/app.py"]
    assert any(e["body"].get("existing_test_reused") for e in service.store.events(item["id"]) if e["kind"] == "reproducer")


def test_manually_reported_bug_with_failing_regression_is_repairable(service):
    class ExistingRunner(FakeRunner):
        def checks(self, root, profile):
            return [self.execute(root, profile.packages[0], ["python", "-m", "pytest", "tests"]).model_dump()]
    service.runner = ExistingRunner()
    item = queued(service)
    service.work_once()
    result = service.store.incident(item["id"])
    assert result["status"] == "AWAITING_APPROVAL"
    assert result["candidate"]["verification"]["before"]["code"] == 1
    assert result["candidate"]["verification"]["after"]["code"] == 0


def test_investigator_can_correct_bad_citation_on_second_evidence_round(service):
    class RecoveringGateway(FakeGateway):
        investigations = 0
        def ask(self, identifier, profile, role, context, schema):
            if role == "investigator":
                self.investigations += 1
                if self.investigations == 1:
                    return Diagnosis(classification="application", summary="Zero division", queries=["divide"], evidence=["invented.py:999"])
            return super().ask(identifier, profile, role, context, schema)
    service.gateway = RecoveringGateway()
    queued(service)
    service.work_once()
    assert service.store.incidents()[0]["status"] == "AWAITING_APPROVAL"
    assert service.gateway.investigations == 2


@pytest.mark.parametrize("path", ["../escape.py", "/absolute.py", "C:/secret.py", ".github/workflows/run.py", "src/../../x.py", "src\\escape.py", "package.json"])
def test_protected_paths(tmp_path, profile, path):
    with pytest.raises(ValueError):
        apply_edits(tmp_path, [Edit(path=path, after="pass\n")], profile)


def test_ambiguous_patch_and_test_weakening(tmp_path, profile):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/app.py").write_text("x = 1\ny = 1\n")
    with pytest.raises(ValueError):
        apply_edits(tmp_path, [Edit(path="src/app.py", before="1", after="2")], profile)
    with pytest.raises(ValueError):
        apply_edits(tmp_path, [Edit(path="tests/test_x.py", after="pass")], profile, source_only=True)


def test_dedup_claim_recovery_and_budget(tmp_path):
    store = Store(tmp_path / "db")
    first = store.enqueue("a/b", SHA, "ci", "same", {})
    assert store.enqueue("a/b", SHA, "ci", "same", {})["id"] == first["id"]
    assert store.claim()["id"] == first["id"]
    assert store.claim() is None
    store.recover()
    assert store.claim()["id"] == first["id"]
    store.reserve_call(first["id"], 1)
    with pytest.raises(RuntimeError):
        store.reserve_call(first["id"], 1)


def test_node_and_mixed_detection(tmp_path):
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend/requirements.txt").write_text("pytest")
    (tmp_path / "package.json").write_text('{"scripts":{"test":"node --test"}}')
    assert {p["language"] for p in detect(tmp_path)} == {"python", "node"}


def test_api_auth_and_signed_webhook(service, monkeypatch):
    monkeypatch.setenv("REPAIR_API_TOKEN", "test-token")
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "secret")
    async def request(method, path, **kwargs):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(service=service)), base_url="http://test") as client:
            return await client.request(method, path, **kwargs)
    assert asyncio.run(request("GET", "/incidents")).status_code == 401
    assert asyncio.run(request("GET", "/incidents", headers={"Authorization": "Bearer test-token"})).status_code == 200
    payload = json.dumps({"installation": {"id": 1}, "repository": {"full_name": "owner/repo"}}).encode()
    signature = "sha256=" + hmac.new(b"secret", payload, hashlib.sha256).hexdigest()
    assert valid_signature(payload, signature, "secret")
    assert asyncio.run(request("POST", "/webhooks/github", content=payload)).status_code == 401
    assert asyncio.run(request("POST", "/webhooks/github", content=payload, headers={"x-hub-signature-256": signature})).status_code == 202
    assert service.store.get("reconcile:owner/repo")
