"""Runs exclusively inside an isolated preparation container."""
import json
import os
import re
import subprocess
from pathlib import Path


def run(command, cwd):
    print('Preparing:', json.dumps(command), flush=True)
    subprocess.run(command, cwd=cwd, check=True, timeout=600)


def main():
    plans = json.loads(Path('/opt/sre/plans.json').read_text())
    os.environ.update(HTTPS_PROXY='http://registry-proxy:3128', HTTP_PROXY='http://registry-proxy:3128', NO_PROXY='',
                      npm_config_proxy='http://registry-proxy:3128', npm_config_https_proxy='http://registry-proxy:3128',
                      npm_config_registry='https://registry.npmjs.org', PIP_INDEX_URL='https://pypi.org/simple', PIP_DISABLE_PIP_VERSION_CHECK='1')
    for plan in plans:
        root = Path('/workspace') / plan['path']
        if plan['language'] == 'python':
            requirements = [file for file in ('requirements.txt', 'requirements-dev.txt') if (root / file).exists()]
            for file in requirements:
                # Credentials, arbitrary indexes and direct source URLs are not allowed.
                content = (root / file).read_text()
                if re.search(r'(?m)^\s*(?:-e|--index|--extra-index|--trusted-host)|(?:git\+|https?://|file:)', content):
                    raise ValueError('Unsupported dependency source in ' + file)
                run(['python', '-m', 'pip', 'install', '-r', file], root)
            deps = plan.get('dependencies', []) + plan.get('build_requires', [])
            if any('://' in item or ' @ ' in item for item in deps):
                raise ValueError('Direct dependency URLs require a separate approved environment')
            if deps:
                run(['python', '-m', 'pip', 'install', *deps], root)
            # Stage build dependencies for offline editable project installation by the verifier.
            if (root / 'pyproject.toml').exists() or (root / 'setup.py').exists():
                run(['python', '-m', 'pip', 'install', '--no-build-isolation', '--no-deps', '-e', '.'], root)
        elif plan['language'] == 'node':
            if plan.get('workspace_root') is not None:
                continue  # The parent workspace install prepares its local dependants.
            manager = plan['manager']
            spec = plan.get('manager_spec', '')
            if spec and not re.fullmatch(r'(?:npm|pnpm|yarn)@[0-9]+\.[0-9]+\.[0-9]+(?:\+[A-Za-z0-9.]+)?', spec):
                raise ValueError('Package manager must use an exact version')
            if manager == 'pnpm':
                version = spec.split('@')[1].split('+')[0] if spec else '10.11.0'
                run(['npm', 'install', '-g', 'pnpm@' + version], root)
                run(['pnpm', 'install', '--frozen-lockfile'] if (root / 'pnpm-lock.yaml').exists() else ['pnpm', 'install'], root)
            elif manager == 'yarn':
                version = spec.split('@')[1].split('+')[0] if spec else '1.22.22'
                package = '@yarnpkg/cli-dist@' + version if int(version.split('.')[0]) >= 2 else 'yarn@' + version
                run(['npm', 'install', '-g', '--force', package], root)
                run(['yarn', 'install', '--immutable'] if int(version.split('.')[0]) >= 2 else ['yarn', 'install', '--frozen-lockfile'], root)
            else:
                run(['npm', 'ci', '--no-audit', '--no-fund'] if (root / 'package-lock.json').exists() else ['npm', 'install', '--no-audit', '--no-fund'], root)
    print('Environment prepared', flush=True)


if __name__ == '__main__':
    main()
