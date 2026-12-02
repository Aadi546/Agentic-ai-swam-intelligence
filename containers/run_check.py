"""Trusted offline runner. Copies source/dependencies into a writable container-only tree."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def run(command, cwd):
    print('Executing:', json.dumps(command), flush=True)
    return subprocess.run(command, cwd=cwd, check=False).returncode


def main():
    package, command = json.loads(sys.argv[1]), json.loads(sys.argv[2])
    workspace = Path(tempfile.mkdtemp(prefix='sre-')) / 'workspace'
    shutil.copytree('/workspace', workspace, symlinks=True)
    # Retain prepared dependencies but always overlay the exact verification snapshot.
    shutil.copytree('/input', workspace, dirs_exist_ok=True, symlinks=False)
    for parent, directories, files in os.walk(workspace, followlinks=False):
        for name in directories + files:
            link = Path(parent) / name
            if link.is_symlink():
                destination = os.readlink(link)
                if destination.startswith('/workspace/'):
                    link.unlink()
                    link.symlink_to(str(workspace / destination.removeprefix('/workspace/')))
    cwd = workspace / package['path']
    os.environ.update(HOME='/tmp', CI='true', PYTHONPATH=str(cwd) + ':' + str(cwd / 'src'), NODE_PATH=str(cwd / 'node_modules'))
    for key in list(os.environ):
        if 'proxy' in key.lower() or key.startswith(('GITHUB_', 'GH_', 'REPAIR_', 'OLLAMA_', 'GEMINI_', 'GROQ_')):
            os.environ.pop(key, None)
    if package['language'] == 'python' and ((cwd / 'pyproject.toml').exists() or (cwd / 'setup.py').exists()):
        code = run(['python', '-m', 'pip', 'install', '--user', '--no-index', '--no-build-isolation', '--no-deps', '-e', '.'], cwd)
        if code:
            return code
    if command[:2] == ['sre-check', 'cmake']:
        build = Path(tempfile.mkdtemp(prefix='cmake-'))
        for step in (['cmake', '-S', '.', '-B', str(build), '-DBUILD_TESTING=ON', '-DFETCHCONTENT_FULLY_DISCONNECTED=ON'],
                     ['cmake', '--build', str(build), '-j', '2'], ['ctest', '--test-dir', str(build), '--output-on-failure', '--no-tests=error']):
            code = run(step, cwd)
            if code:
                return code
        return 0
    if command[:2] == ['sre-check', 'cpp-syntax']:
        files = [str(p.relative_to(cwd)) for p in cwd.rglob('*') if p.suffix in ('.cpp', '.cc', '.cxx') and 'build' not in p.parts]
        for file in files[:100]:
            code = run(['g++', '-std=c++17', '-fsyntax-only', '-I.', '-Iinclude', '-Isrc', './' + file], cwd)
            if code:
                return code
        return 0 if files else 2
    if command[:2] == ['sre-check', 'cpp-test']:
        test = cwd / command[2]
        if not test.resolve().is_relative_to(cwd.resolve()):
            raise ValueError('Test path escape')
        includes = re.search(r'^// SRE_SOURCES:\s*(.*)$', test.read_text(), re.MULTILINE)
        sources = includes.group(1).split() if includes else []
        for path in sources:
            file = cwd / path
            if file.suffix not in ('.cpp', '.cc', '.cxx', '.c') or not file.resolve().is_relative_to(cwd.resolve()) or not file.is_file():
                raise ValueError('Unsupported C++ test source')
        binary = str(Path(tempfile.mkdtemp()) / 'challenge')
        code = run(['g++', '-std=c++17', '-I.', '-Iinclude', '-Isrc', './' + command[2], *['./' + source for source in sources], '-o', binary], cwd)
        return code or run([binary], cwd)
    return run(command, cwd)


if __name__ == '__main__':
    sys.exit(main())
