"""GitHub App transport, immutable snapshots, and idempotent PR publishing."""
import hashlib
import hmac
import io
import json
import os
import re
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

import httpx
import jwt


def valid_signature(body, signature, secret):
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return bool(secret) and hmac.compare_digest(expected, signature or "")


class GitHub:
    def __init__(self, installation_id, client=None):
        self.installation_id = installation_id
        self.client = client or httpx.Client(timeout=45)
        self.token = None
        self.expires = 0
        self.retry_at = 0

    def auth(self):
        if self.token and time.time() < self.expires:
            return self.token
        key = Path(os.environ["GITHUB_APP_PRIVATE_KEY_PATH"]).read_text()
        now = int(time.time())
        bearer = jwt.encode({"iat": now - 60, "exp": now + 540, "iss": os.environ["GITHUB_APP_ID"]}, key, algorithm="RS256")
        response = self.client.post(f"https://api.github.com/app/installations/{self.installation_id}/access_tokens",
                                    headers={"Authorization": f"Bearer {bearer}", "Accept": "application/vnd.github+json"})
        response.raise_for_status()
        self.token = response.json()["token"]
        self.expires = now + 3000
        return self.token

    def request(self, method, path, **kwargs):
        if time.time() < self.retry_at:
            raise RuntimeError(f"GitHub backoff until {int(self.retry_at)}")
        if method not in ("GET", "HEAD"):
            # Serialize writes with at least one second between mutations.
            delay = 1 - (time.monotonic() - getattr(self, "last_write", 0))
            if delay > 0:
                time.sleep(delay)
            self.last_write = time.monotonic()
        headers = {"Authorization": f"Bearer {self.auth()}", "Accept": "application/vnd.github+json"}
        headers.update(kwargs.pop("headers", {}))
        response = self.client.request(method, "https://api.github.com" + path, headers=headers, **kwargs)
        if response.status_code in (403, 429):
            self.retry_at = max(time.time() + int(response.headers.get("retry-after", "60")),
                                float(response.headers.get("x-ratelimit-reset", "0")))
            raise RuntimeError("GitHub permission/rate limit: wait until " + response.headers.get("x-ratelimit-reset", "retry later"))
        if response.status_code != 304 and not response.is_redirect:
            response.raise_for_status()
        return response

    def head(self, profile):
        return self.request("GET", f"/repos/{profile.full_name}/commits/{quote(profile.branch, safe='')}").json()["sha"]

    def history(self, query=""):
        commits = self.request("GET", f"/repos/{self.repository}/commits?per_page=5").json()
        return json.dumps([{"sha": c["sha"], "message": c["commit"]["message"]} for c in commits])

    def inspect(self, commit):
        if not re.fullmatch(r"[a-f0-9]{40}", commit):
            raise ValueError("Expected full commit SHA")
        item = self.request("GET", f"/repos/{self.repository}/commits/{commit}").json()
        return json.dumps({"sha": item["sha"], "message": item["commit"]["message"],
                           "files": [{"filename": f["filename"], "patch": f.get("patch", "")} for f in item.get("files", [])[:8]]})[:16000]

    def snapshot(self, repo, sha, destination):
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise ValueError("Snapshot must use a full commit SHA")
        response = self.request("GET", f"/repos/{repo}/zipball/{sha}")
        if response.is_redirect:
            url = httpx.URL(response.headers["location"])
            if url.scheme != "https" or url.host != "codeload.github.com":
                raise ValueError("Unexpected archive host")
            response = self.client.get(str(url))  # Never forward installation authorization.
            response.raise_for_status()
        if len(response.content) > 50_000_000:
            raise ValueError("Repository archive exceeds 50 MB limit")
        root = Path(destination).resolve()
        root.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 100_000_000 or len(archive.infolist()) > 10000:
                raise ValueError("Expanded repository exceeds limits")
            for item in archive.infolist():
                parts = item.filename.split("/")[1:]
                if not parts or not any(parts):
                    continue
                if any(p in ("..", ".git") or "\\" in p or ":" in p for p in parts):
                    raise ValueError("Unsafe archive path")
                if (item.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("Symlinks are not supported")
                target = root.joinpath(*parts).resolve()
                if not target.is_relative_to(root):
                    raise ValueError("Archive path escape")
                if item.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(archive.read(item))

    def poll(self, profile, store):
        """Paginate before advancing ETags so interrupted reconciliation is replayable."""
        repo = profile.full_name
        head = self.head(profile)
        previous = store.get(f"head:{repo}")
        now = time.time()
        advance_head = True
        if store.get("since:" + repo) is None:
            store.put("since:" + repo, datetime.fromtimestamp(now - 86400, UTC).isoformat())
        if previous and previous != head and profile.proactive and now - store.get(f"scan:{repo}", 0) >= 900:
            comparison = self.request("GET", f"/repos/{repo}/compare/{previous}...{head}").json()
            files = [x["filename"] for x in comparison.get("files", [])][:100]
            store.enqueue(repo, head, "push", f"push:{repo}:{head}", {"changed_files": files})
            store.put(f"scan:{repo}", now)
        elif previous and previous != head and profile.proactive:
            advance_head = False
        if advance_head:
            store.put(f"head:{repo}", head)
        paths = [
            (f"/repos/{repo}/actions/runs?branch={quote(profile.branch, safe='')}&status=completed&per_page=100&created={quote('>=' + store.get('since:' + repo, datetime.fromtimestamp(now - 86400, UTC).isoformat()), safe='')}", "workflow_runs"),
            (f"/repos/{repo}/issues?state=open&labels=agent%3Ainvestigate&per_page=100", None),
        ]
        for path, field in paths:
            key = f"etag:{repo}:{field}"
            etag = store.get(key)
            first_etag = None
            page = 1
            while True:
                response = self.request("GET", path + f"&page={page}", headers={"If-None-Match": etag} if page == 1 and etag else {})
                if response.status_code == 304:
                    break
                if page == 1:
                    first_etag = response.headers.get("etag")
                items = response.json()[field] if field else response.json()
                for item in items:
                    if field:
                        if item.get("conclusion") != "failure" or item.get("name") not in profile.workflows:
                            continue
                        store.enqueue(repo, item["head_sha"], "ci", f"ci:{repo}:{item['id']}:{item.get('run_attempt', 1)}",
                                      {"run_id": item["id"], "url": item.get("html_url"), "name": item.get("name")})
                    elif "pull_request" not in item:
                        store.enqueue(repo, head, "issue", f"issue:{repo}:{item['number']}:{item['updated_at']}",
                                      {"number": item["number"], "updated_at": item["updated_at"], "title": item["title"], "body": item.get("body") or ""})
                if 'rel="next"' not in response.headers.get("link", ""):
                    break
                page += 1
            if first_etag:
                store.put(key, first_etag)

    def failure_logs(self, repo, run_id):
        jobs = self.request("GET", f"/repos/{repo}/actions/runs/{int(run_id)}/jobs?per_page=100").json()["jobs"]
        logs = []
        for job in jobs:
            if job.get("conclusion") != "failure":
                continue
            response = self.request("GET", f"/repos/{repo}/actions/jobs/{job['id']}/logs")
            if response.is_redirect:
                # Signed log URL is ephemeral; never send the installation token to it.
                url = httpx.URL(response.headers["location"])
                if url.scheme != "https":
                    raise ValueError("Invalid log URL")
                response = self.client.get(str(url))
                response.raise_for_status()
            logs.append(response.text[-20000:])
        return "\n".join(logs)[:50000]

    def publish(self, profile, incident, candidate):
        repo = profile.full_name
        prefix = f"/repos/{repo}"
        branch = "agent/fix/" + incident["id"]
        base = candidate["base_sha"]
        if self.head(profile) != base:
            raise ValueError("Default branch changed; new verification and approval required")
        commit = self.request("GET", f"{prefix}/git/commits/{base}").json()
        tree = []
        for path, content in sorted(candidate["files"].items()):
            blob = self.request("POST", prefix + "/git/blobs", json={"content": content, "encoding": "utf-8"}).json()
            tree.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        new_tree = self.request("POST", prefix + "/git/trees", json={"base_tree": commit["tree"]["sha"], "tree": tree}).json()["sha"]
        refs = self.request("GET", f"{prefix}/git/matching-refs/heads/{branch}").json()
        exact = next((r for r in refs if r["ref"] == "refs/heads/" + branch), None)
        if exact:
            published = self.request("GET", prefix + "/git/commits/" + exact["object"]["sha"]).json()
            if published["tree"]["sha"] != new_tree or [p["sha"] for p in published["parents"]] != [base]:
                raise ValueError("Repair branch has changed; refusing to overwrite human edits")
            sha = exact["object"]["sha"]
        else:
            if self.head(profile) != base:
                raise ValueError("Default branch changed before publication")
            sha = self.request("POST", prefix + "/git/commits", json={"message": "fix: " + candidate["summary"][:100], "tree": new_tree, "parents": [base]}).json()["sha"]
            self.request("POST", prefix + "/git/refs", json={"ref": "refs/heads/" + branch, "sha": sha})
        prs = self.request("GET", prefix + "/pulls", params={"state": "all", "head": repo.split('/')[0] + ":" + branch}).json()
        marker = f"<!-- repair-incident:{incident['id']} -->"
        existing = next((p for p in prs if marker in (p.get("body") or "")), None)
        if existing:
            return {"number": existing["number"], "url": existing["html_url"], "sha": sha, "branch": branch}
        if self.head(profile) != base:
            raise ValueError("Default branch changed; draft PR was not created")
        body = (f"{marker}\n{candidate['summary']}\n\nBase: `{base}`\nCandidate: `{candidate['hash']}`\n\n"
                f"Verification:\n```json\n{json.dumps(candidate['verification'], indent=2)[:30000]}\n```\n\n"
                f"Review: {candidate['review']['explanation']}\n\nEvidence:\n{candidate.get('evidence', '')[:12000]}\n\n"
                "Generated repair; human review and merge required. Local verification does not establish production recovery.")
        if incident.get("trigger") == "issue":
            body += f"\n\nRefs #{incident['details']['number']}"
        pr = self.request("POST", prefix + "/pulls", json={"title": "fix: " + candidate["summary"][:100], "head": branch,
                          "base": profile.branch, "body": body, "draft": True}).json()
        return {"number": pr["number"], "url": pr["html_url"], "sha": sha, "branch": branch}
