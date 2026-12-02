import io
import time
import zipfile

import httpx
import pytest

from src.repair.github import GitHub
from src.repair.models import Package, RepositoryProfile
from src.repair.store import Store

SHA = "a" * 40


def client(handler):
    gh = GitHub(1, httpx.Client(transport=httpx.MockTransport(handler)))
    gh.token = "not-a-real-token"
    gh.expires = time.time() + 100
    return gh


def profile():
    return RepositoryProfile(full_name="a/b", installation_id=1, allowed_paths=["src"], workflows=["Tests"],
        packages=[Package(language="node", image="node", checks=[["npm", "test"]], test_paths=["tests"])])


@pytest.mark.parametrize("path", ["prefix/../evil.py", "prefix/C:/evil.py", "prefix/.git/config"])
def test_archive_rejects_unsafe_paths(tmp_path, path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(path, "bad")
    gh = client(lambda request: httpx.Response(200, content=buffer.getvalue()))
    with pytest.raises(ValueError):
        gh.snapshot("a/b", SHA, tmp_path / "snapshot")


def test_archive_redirect_does_not_forward_token(tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("prefix/src/app.js", "exports.x = 1")
    def handler(request):
        if request.url.host == "api.github.com":
            return httpx.Response(302, headers={"location": "https://codeload.github.com/a/b/zip/" + SHA})
        assert "authorization" not in request.headers
        return httpx.Response(200, content=buffer.getvalue())
    client(handler).snapshot("a/b", SHA, tmp_path)
    assert (tmp_path / "src/app.js").read_text() == "exports.x = 1"


def test_poll_deduplicates_and_filters_workflows(tmp_path):
    def handler(request):
        if "/commits/" in request.url.path:
            return httpx.Response(200, json={"sha": SHA})
        if "/actions/" in request.url.path:
            return httpx.Response(200, json={"workflow_runs": [
                {"id": 2, "name": "Tests", "conclusion": "failure", "head_sha": SHA},
                {"id": 3, "name": "Deploy", "conclusion": "failure", "head_sha": SHA},
            ]})
        return httpx.Response(200, json=[])
    gh = client(handler)
    store = Store(tmp_path / "db")
    gh.poll(profile(), store)
    gh.poll(profile(), store)
    assert len(store.incidents()) == 1
    assert store.incidents()[0]["details"]["run_id"] == 2


def test_rate_limit_is_explicit():
    gh = client(lambda _: httpx.Response(429, headers={"x-ratelimit-reset": "12345"}))
    with pytest.raises(RuntimeError, match="12345"):
        gh.head(profile())


def test_existing_branch_with_human_edits_is_not_overwritten():
    writes = []
    def handler(request):
        path = request.url.path
        if request.method == "POST":
            writes.append(path)
        if "/commits/main" in path:
            return httpx.Response(200, json={"sha": SHA})
        if path.endswith("/git/blobs"):
            return httpx.Response(201, json={"sha": "blob"})
        if path.endswith("/git/trees"):
            return httpx.Response(201, json={"sha": "expected-tree"})
        if "matching-refs" in path:
            return httpx.Response(200, json=[{"ref": "refs/heads/agent/fix/id", "object": {"sha": "human"}}])
        if path.endswith("/human"):
            return httpx.Response(200, json={"tree": {"sha": "human-tree"}, "parents": [{"sha": SHA}]})
        return httpx.Response(200, json={"tree": {"sha": "base-tree"}})
    gh = client(handler)
    with pytest.raises(ValueError, match="human edits"):
        gh.publish(profile(), {"id": "id"}, {"base_sha": SHA, "files": {"src/app.js": "fixed"}})
    assert not any(path.endswith(("/git/refs", "/pulls")) for path in writes)
