"""Install a checksum-verified portable GitHub CLI inside the project data directory."""
import hashlib
import io
import zipfile
from pathlib import Path

import httpx


def install(version='2.105.0'):
    archive = f'gh_{version}_windows_amd64.zip'
    base = f'https://github.com/cli/cli/releases/download/v{version}/'
    with httpx.Client(timeout=120, follow_redirects=True, trust_env=False) as client:
        checksums = client.get(base + f'gh_{version}_checksums.txt')
        checksums.raise_for_status()
        expected = next(line.split()[0] for line in checksums.text.splitlines() if line.split()[-1] == archive)
        response = client.get(base + archive)
        response.raise_for_status()
    if hashlib.sha256(response.content).hexdigest() != expected:
        raise ValueError('GitHub CLI archive checksum mismatch')
    destination = Path(__file__).resolve().parents[2] / 'data/tools/github-cli'
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(response.content)) as source:
        executable = next(p for p in source.namelist() if p.endswith('/bin/gh.exe') or p == 'bin/gh.exe')
        path = destination / 'gh.exe'
        path.write_bytes(source.read(executable))
    return path


if __name__ == '__main__':
    print(install())
