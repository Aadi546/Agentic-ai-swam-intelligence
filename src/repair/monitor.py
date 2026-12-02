"""Independent runtime collector and explicitly registered application deployments."""
import json
import subprocess
import time
import uuid
from datetime import UTC, datetime

from .runtime import redact
from .team_models import RuntimeEvent


class RuntimeMonitor:
    def __init__(self, service):
        self.service = service

    def start(self, repo):
        profile = self.service.store.profile(repo)
        if not profile or not profile.enabled or not profile.service_command or not profile.service_port or not profile.host_port:
            raise ValueError("Enable a repository with approved service command and ports first")
        source = self.service.source_for(profile)
        sha = source.head(profile)
        identifier = uuid.uuid4().hex
        root = self.service.root / "deployments" / identifier / "source"
        source.snapshot(repo, sha, root)
        container = "sre-service-" + identifier
        package = profile.packages[0]
        started = datetime.now(UTC).isoformat()
        command = ["podman", "create", "--pull=never", "--name", container,
                   "--cap-drop=all", "--security-opt=no-new-privileges", "--memory=256m", "--cpus=1", "--pids-limit=64", "--user=65534:65534",
                   "--publish", f"127.0.0.1:{profile.host_port}:{profile.service_port}", "--workdir", "/workspace" + ("/" + package.path if package.path != "." else ""),
                   "--env", "BIND_HOST=0.0.0.0", "--env", "PYTHONUNBUFFERED=1", "--env", "DEPLOYMENT_ID=" + identifier,
                   "--env", "SOURCE_COMMIT=" + sha, package.image, *profile.service_command]
        created = False
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=30)
            created = True
            subprocess.run(["podman", "cp", "--archive=true", str(root.resolve()) + "/.", container + ":/workspace"], check=True, capture_output=True, timeout=30)
            subprocess.run(["podman", "start", container], check=True, capture_output=True, timeout=30)
            deployment = {"id": identifier, "repo": repo, "commit": sha, "container": container, "active": True,
                          "url": f"http://127.0.0.1:{profile.host_port}", "last_poll": started, "events": 0}
            self.service.store.save_deployment(deployment)
            return deployment
        except (OSError, subprocess.SubprocessError) as exc:
            if created:
                subprocess.run(["podman", "rm", "--force", container], check=False, capture_output=True, timeout=30)
            detail = exc.stderr.decode(errors='replace') if isinstance(getattr(exc, 'stderr', None), bytes) else str(exc)
            raise RuntimeError("Deployment failed: " + redact(detail)[-2000:]) from exc

    def stop(self, identifier):
        deployment = self.service.store.deployment(identifier)
        if deployment.get('kind') == 'external':
            return self.service.store.patch_deployment(identifier, {'active': False})
        expected = "sre-service-" + identifier
        if deployment["container"] != expected:
            raise ValueError("Unrecognized managed container")
        subprocess.run(["podman", "rm", "--force", expected], check=True, capture_output=True, timeout=30)
        return self.service.store.patch_deployment(identifier, {'active': False})

    def collect_once(self):
        for deployment in self.service.store.deployments():
            if not deployment["active"] or deployment.get('kind') == 'external':
                continue
            since = deployment.get("last_poll", "0")
            started = datetime.now(UTC).isoformat()
            try:
                result = subprocess.run(["podman", "logs", "--timestamps", "--since", since, deployment["container"]],
                                        capture_output=True, text=True, check=True, timeout=15)
                for line in (result.stdout + '\n' + result.stderr).splitlines():
                    _, _, payload = line.partition(' ')
                    if len(payload) > 20000:
                        continue
                    if not payload.lstrip().startswith('{'):
                        continue
                    try:
                        record = json.loads(payload)
                        if not isinstance(record, dict) or record.get("kind") != "runtime_event":
                            continue
                        event = RuntimeEvent.model_validate({k: v for k, v in record.items() if k != "kind"})
                        if event.deployment_id != deployment["id"]:
                            raise ValueError("Container event claimed another deployment")
                        self.service.store.runtime_incident(event)
                        deployment["events"] = deployment.get("events", 0) + 1
                    except (ValueError, KeyError):
                        deployment["invalid_events"] = deployment.get("invalid_events", 0) + 1
                deployment["last_poll"] = started
                deployment.pop("error", None)
            except (OSError, subprocess.SubprocessError) as exc:
                deployment["error"] = redact(str(exc))
            # A concurrent stop must not be overwritten by a collector's stale active=True.
            self.service.store.patch_deployment(deployment['id'], {k: v for k, v in deployment.items() if k not in ('id', 'active', 'repo', 'commit', 'container', 'url')})

    def loop(self):
        while True:
            self.collect_once()
            time.sleep(2)
