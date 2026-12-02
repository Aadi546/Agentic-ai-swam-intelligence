"""Cached Podman environments with registry-only preparation and offline verification."""
import json
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from .adapters import BASE_IMAGES
from .index import execution_safe
from .models import digest
from .runtime import redact


class EnvironmentBuilder:
    def __init__(self, service):
        self.service = service
        self.project = Path(__file__).resolve().parents[2]

    def run(self, command, timeout=600, check=True):
        result = subprocess.run(['podman', *command], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout, check=False,
                                env={k: v for k, v in os.environ.items() if k not in ('CONTAINER_HOST', 'DOCKER_HOST')})
        if check and result.returncode:
            raise RuntimeError('Environment preparation failed: ' + redact((result.stdout + result.stderr)[-10000:]))
        return result

    def base(self, language):
        # Trusted script changes invalidate toolchain and prepared-environment caches.
        fingerprint = digest((self.project / 'containers/run_check.py').read_text() + (self.project / 'containers/prepare_environment.py').read_text())[:10]
        image = BASE_IMAGES[language] + '-' + fingerprint
        if self.run(['image', 'exists', image], check=False).returncode:
            containerfile = {'python': 'python-v3', 'node': 'node-v3', 'cpp': 'cpp'}[language]
            self.run(['build', '-t', image, '-f', str(self.project / 'containers' / (containerfile + '.Containerfile')), str(self.project)], timeout=900)
        return self.run(['image', 'inspect', '--format', '{{.Id}}', image]).stdout.strip()

    def prepare(self, root, plans, sha, event_id):
        active = [p for p in plans if p.get('language') in BASE_IMAGES and p.get('status') != 'UNSUPPORTED' and p.get('checks')]
        if not active:
            return plans
        # One complete image per toolchain, with all same-language packages staged.
        for language in sorted({p['language'] for p in active}):
            group = [p for p in active if p['language'] == language]
            self.service.store.event(event_id, 'environment_started', {'language': language, 'packages': [p['path'] for p in group], 'network': 'registry-only preparation; offline validation'})
            try:
                base = self.base(language)
                key = digest(json.dumps([base, sha, group, 'registry-policy-v3.1'], sort_keys=True))
                cached = self.service.store.get('environment:' + key)
                if cached and self.run(['image', 'exists', cached['image']], check=False).returncode == 0:
                    image = cached['image']
                else:
                    image = self.build(root, group, base, key)
                    self.service.store.put('environment:' + key, {'image': image, 'sha': sha, 'language': language})
                for plan in group:
                    plan.update(status='READY', image=image, environment_key=key, source_sha=sha)
                self.service.store.event(event_id, 'environment_completed', {'language': language, 'image_digest': image, 'packages': [p['path'] for p in group]})
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                for plan in group:
                    plan.update(status='BLOCKED', error=redact(str(exc)))
                self.service.store.event(event_id, 'environment_blocked', {'language': language, 'error': redact(str(exc))})
        return plans

    def build(self, root, plans, base, key):
        identifier = uuid.uuid4().hex
        network, proxy, builder = ['sre-' + prefix + '-' + identifier for prefix in ('net', 'proxy', 'prepare')]
        created = []
        try:
            # C++ FetchContent is disabled; its toolchain preparation needs no repository network.
            if plans[0]['language'] != 'cpp':
                proxy_image = 'localhost/sre-registry-proxy:' + digest((self.project / 'containers/registry_proxy.py').read_text())[:12]
                if self.run(['image', 'exists', proxy_image], check=False).returncode:
                    self.run(['build', '-t', proxy_image, '-f', str(self.project / 'containers/proxy.Containerfile'), str(self.project)], timeout=600)
                self.run(['network', 'create', '--internal', network])
                created.append(('network', network))
                self.run(['create', '--name', proxy, '--network=bridge', '--cap-drop=all', '--security-opt=no-new-privileges', '--memory=128m', '--pids-limit=32', proxy_image])
                created.append(('container', proxy))
                self.run(['start', proxy])
                # Internal-network DNS deliberately refuses external resolution. Preserve
                # the gateway's egress DNS while clients retain the internal-only DNS.
                resolv = self.run(['exec', proxy, 'cat', '/etc/resolv.conf']).stdout
                self.run(['network', 'connect', '--alias', 'registry-proxy', network, proxy])
                self.run(['exec', '--user=0:0', proxy, 'python', '-c', "from pathlib import Path; import sys; Path('/etc/resolv.conf').write_text(sys.argv[1])", resolv])
            self.run(['create', '--name', builder, '--network=' + (network if plans[0]['language'] != 'cpp' else 'none'),
                      '--user=0:0', '--cap-drop=all', '--security-opt=no-new-privileges', '--memory=2g', '--cpus=2', '--pids-limit=256',
                      base, 'python3', '/opt/sre/prepare_environment.py'])
            created.append(('container', builder))
            with tempfile.TemporaryDirectory(prefix='sre-env-', dir=self.service.root) as directory:
                stage = Path(directory) / 'source'
                def ignore(path, names):
                    relative = Path(path).relative_to(root)
                    return [name for name in names if not execution_safe(relative / name)]
                shutil.copytree(root, stage, ignore=ignore)
                planfile = Path(directory) / 'plans.json'
                planfile.write_text(json.dumps(plans), encoding='utf-8')
                self.run(['cp', '--archive=true', str(stage.resolve()) + '/.', builder + ':/workspace'])
                self.run(['cp', str(planfile.resolve()), builder + ':/opt/sre/plans.json'])
                self.run(['start', '--attach', builder], timeout=1200)
                code = self.run(['inspect', '--format', '{{.State.ExitCode}}', builder]).stdout.strip()
                if code != '0':
                    raise RuntimeError('Dependency preparation exited ' + code)
                tag = 'localhost/sre-environment:' + key[:24]
                self.run(['commit', '--change', 'USER 65534:65534', builder, tag], timeout=120)
                return self.run(['image', 'inspect', '--format', '{{.Id}}', tag]).stdout.strip()
        except RuntimeError as exc:
            gateway = self.run(['logs', proxy], check=False).stdout if ('container', proxy) in created else ''
            raise RuntimeError(str(exc) + '\nRegistry gateway: ' + gateway[-1000:]) from exc
        finally:
            for kind, name in reversed(created):
                try:
                    self.run(['rm', '--force', name] if kind == 'container' else ['network', 'rm', name], timeout=30, check=False)
                except (OSError, subprocess.SubprocessError):
                    pass
