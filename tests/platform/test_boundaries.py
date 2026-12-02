import subprocess

import httpx
import pytest

from src.repair.agents import ModelGateway
from src.repair.models import Diagnosis, Package, RepositoryProfile
from src.repair.runtime import PodmanRunner
from src.repair.store import Store


def setup(tmp_path):
    store = Store(tmp_path / "db")
    incident = store.enqueue("a/b", "a" * 40, "manual", "test", {})
    profile = RepositoryProfile(full_name="a/b", installation_id=1, allowed_paths=["src"], packages=[
        Package(language="node", image="node", checks=[["npm", "test"]], test_paths=["tests"])])
    return store, incident, profile


def test_invalid_model_output_has_bounded_repair_and_no_confident_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("REPAIR_MODEL_PROVIDER", "ollama")
    store, incident, profile = setup(tmp_path)
    client = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"message": {"content": "not json"}})))
    with pytest.raises(ValueError, match="twice"):
        ModelGateway(store, client).ask(incident["id"], profile, "triage", {}, Diagnosis)
    assert store.incident(incident["id"])["model_calls"] == 2
    assert [event["kind"] for event in store.events(incident["id"])] == ["invalid_model_output", "invalid_model_output"]


def test_quota_failure_never_changes_provider(tmp_path, monkeypatch):
    monkeypatch.setenv("REPAIR_MODEL_PROVIDER", "ollama")
    store, incident, profile = setup(tmp_path)
    calls = []
    def respond(request):
        calls.append(str(request.url))
        return httpx.Response(429)
    with pytest.raises(RuntimeError, match="quota"):
        ModelGateway(store, httpx.Client(transport=httpx.MockTransport(respond))).ask(incident["id"], profile, "triage", {}, Diagnosis)
    assert len(calls) == 1
    assert "127.0.0.1" in calls[0]


def test_private_cloud_requires_profile_opt_in(tmp_path, monkeypatch):
    monkeypatch.setenv("REPAIR_MODEL_PROVIDER", "gemini")
    store, incident, profile = setup(tmp_path)
    def forbidden(request):
        pytest.fail("Cloud transport must not be reached")
    with pytest.raises(RuntimeError, match="does not permit"):
        ModelGateway(store, httpx.Client(transport=httpx.MockTransport(forbidden))).ask(incident["id"], profile, "triage", {}, Diagnosis)


def test_sandbox_timeout_has_limits_and_guaranteed_cleanup(tmp_path, monkeypatch):
    commands = []
    monkeypatch.setattr("src.repair.runtime.shutil.which", lambda _: "podman")
    def execute(argv, **kwargs):
        commands.append(argv)
        if "start" in argv:
            raise subprocess.TimeoutExpired(argv, 1)
        return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")
    monkeypatch.setattr("src.repair.runtime.subprocess.run", execute)
    package = Package(language="node", image="node", checks=[["npm", "test"]], test_paths=["tests"])
    result = PodmanRunner(timeout=1).execute(tmp_path, package, ["npm", "test"])
    assert result.code == -1
    create = commands[0]
    assert "--network=none" in create and "--user=65534:65534" in create
    assert "--cap-drop=all" in create and "--pull=never" in create
    assert not any("--volume" in arg or "TOKEN" in arg for arg in create)
    assert commands[-1][:3] == ["podman", "rm", "--force"]
