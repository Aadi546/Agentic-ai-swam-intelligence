"""Manifest-driven execution plans. Repository code runs only inside Podman."""
import json
import re
import tomllib
from pathlib import Path

from .index import EXCLUDED, readable
from .models import Package, safe_path

BASE_IMAGES = {'python': 'localhost/sre-python:v3', 'node': 'localhost/sre-node:v3', 'cpp': 'localhost/sre-cpp:v3'}


def text(path):
    return path.read_text(encoding='utf-8', errors='replace')[:200000] if path.exists() else ''


def detect_projects(root):
    root = Path(root)
    plans, claimed = [], set()
    manifests = [p for p in sorted(root.rglob('*')) if p.is_file() and readable(p.relative_to(root))
                 and not any(part in EXCLUDED for part in p.relative_to(root).parts)]
    # Prefer package manifests over requirements in the same package.
    priority = {'package.json': 0, 'pyproject.toml': 1, 'setup.py': 2, 'requirements.txt': 3, 'CMakeLists.txt': 4}
    manifests.sort(key=lambda p: (len(p.relative_to(root).parts), priority.get(p.name, 10), str(p)))
    for file in manifests:
        if file.name not in priority or file.parent in claimed:
            continue
        directory = file.parent
        path = directory.relative_to(root).as_posix()
        safe_path(path)
        plan = {'path': path, 'manifest': file.relative_to(root).as_posix(), 'status': 'DETECTED', 'warnings': [], 'configuration_paths': []}
        tests = next((p for p in ('tests', 'test', '__tests__') if (directory / p).is_dir()), 'tests')
        try:
            if file.name == 'package.json':
                body = json.loads(text(file))
                if not isinstance(body, dict):
                    raise ValueError('package.json must be an object')
                scripts = body.get('scripts', {})
                deps = {**body.get('dependencies', {}), **body.get('devDependencies', {})}
                manager = body.get('packageManager', '').split('@')[0]
                manager = manager or ('pnpm' if (directory / 'pnpm-lock.yaml').exists() else 'yarn' if (directory / 'yarn.lock').exists() else 'npm')
                if manager not in ('npm', 'pnpm', 'yarn'):
                    raise ValueError('Unsupported package manager')
                framework = next((name for name in ('vitest', 'jest', 'mocha') if name in deps or name in scripts.get('test', '')), 'node')
                checks = [[manager, 'test']] if scripts.get('test') and 'no test specified' not in scripts['test'] else []
                if scripts.get('build'):
                    checks.append([manager, 'run', 'build'])
                if not checks and any(directory.glob('test/**/*.test.js')):
                    checks.append(['node', '--test'])
                plan.update(language='node', manager=manager, framework=framework, checks=checks, test_paths=[tests],
                            dependencies=deps, manager_spec=body.get('packageManager', ''), workspace=body.get('workspaces'), name=body.get('name'))
            elif file.name == 'CMakeLists.txt':
                # A root CMake project owns child CMakeLists; don't independently configure them.
                if any(p.get('language') == 'cpp' and (p['path'] == '.' or path.startswith(p['path'] + '/')) for p in plans):
                    continue
                plan.update(language='cpp', manager='cmake', framework='ctest', checks=[['sre-check', 'cmake']], test_paths=[tests])
            else:
                data = tomllib.loads(text(directory / 'pyproject.toml')) if (directory / 'pyproject.toml').exists() else {}
                req = text(directory / 'requirements.txt') + '\n' + text(directory / 'requirements-dev.txt')
                deps = list(data.get('project', {}).get('dependencies', []))
                extras = data.get('project', {}).get('optional-dependencies', {})
                for key in ('test', 'tests', 'dev'):
                    deps.extend(extras.get(key, []))
                tool = data.get('tool', {})
                pytest = 'pytest' in req or any('pytest' in d for d in deps) or 'pytest' in tool or 'pytest' in text(directory / 'pytest.ini')
                if not pytest:
                    pytest = any('pytest' in text(p) for p in list(directory.glob('test*/**/test*.py'))[:20])
                framework = 'pytest' if pytest else 'unittest'
                checks = [['python', '-m', 'pytest']] if pytest else [['python', '-m', 'unittest', 'discover', '-s', tests]]
                has_tests = any(directory.glob('test*.py')) or any(directory.glob('test*/**/*.py'))
                plan.update(language='python', manager='pip', framework=framework, checks=checks if has_tests else [], test_paths=[tests],
                            dependencies=deps, build_requires=data.get('build-system', {}).get('requires', ['setuptools', 'wheel']))
            if not plan['checks']:
                plan['warnings'].append('No executable test/build command detected; source analysis remains available')
            plans.append(plan)
            claimed.add(directory)
        except (ValueError, TypeError, KeyError) as exc:
            plan.update(status='UNSUPPORTED', error=str(exc), checks=[])
            plans.append(plan)
    if not plans:
        cpp = [p for p in manifests if p.suffix in ('.cpp', '.cc', '.cxx')]
        python = [p for p in manifests if p.suffix == '.py']
        if cpp:
            plans.append({'path': '.', 'language': 'cpp', 'manager': 'g++', 'framework': 'standalone', 'manifest': None,
                          'checks': [['sre-check', 'cpp-syntax']], 'test_paths': ['tests'], 'status': 'DETECTED', 'warnings': ['Syntax checks do not establish runtime correctness'], 'configuration_paths': []})
        elif python:
            tests = [p for p in python if p.name.startswith('test')]
            uses_pytest = any('pytest' in text(p) for p in tests[:20])
            plans.append({'path': '.', 'language': 'python', 'manager': 'pip', 'framework': 'pytest' if uses_pytest else 'unittest', 'manifest': None,
                          'checks': [['python', '-m', 'pytest']] if uses_pytest else [['python', '-m', 'unittest', 'discover']] if tests else [],
                          'test_paths': ['tests'], 'status': 'DETECTED', 'warnings': [], 'configuration_paths': []})
    # Verify all discovered packages: conservative inclusion covers local dependants.
    for plan in plans:
        plan['verification_scope'] = 'All detected packages and local dependants'
        directory = root / plan['path']
        plan['test_paths'] = list(dict.fromkeys(plan.get('test_paths', ['tests']) + original_test_paths(directory)))
        plan['configuration_paths'] = [p.relative_to(root).as_posix() for folder in ('config', 'configs') for p in sorted((directory / folder).glob('*'))
                                       if p.is_file() and p.suffix in ('.json', '.toml') and not re.search(r'secret|credential|token|password', p.name, re.IGNORECASE)]
        if plan.get('language') == 'node':
            parents = [p for p in plans if p.get('language') == 'node' and p['path'] != plan['path']
                       and (p['path'] == '.' or plan['path'].startswith(p['path'] + '/')) and (p.get('workspace') or (root / p['path'] / 'pnpm-workspace.yaml').exists())]
            if parents:
                owner = max(parents, key=lambda p: len(p['path']))
                plan['manager'], plan['manager_spec'], plan['workspace_root'] = owner['manager'], owner['manager_spec'], owner['path']
    return plans


def original_test_paths(root):
    root = Path(root)
    paths = []
    pattern = re.compile(r'(?:^tests?(?:\d+)?\.(?:py|js|ts|cpp|cc|cxx)$|^test_.*\.py$|_test\.py$|\.(?:test|spec)\.[cm]?[jt]sx?$)', re.IGNORECASE)
    for file in root.rglob('*'):
        if not file.is_file() or not readable(file.relative_to(root)):
            continue
        relative = file.relative_to(root)
        if any(p in ('tests', 'test', '__tests__') for p in relative.parts[:-1]):
            index = next(i for i, p in enumerate(relative.parts[:-1]) if p in ('tests', 'test', '__tests__'))
            paths.append(Path(*relative.parts[:index + 1]).as_posix())
        elif pattern.search(file.name):
            paths.append(relative.as_posix())
    return sorted(set(paths))


def package_from_plan(plan):
    return Package(path=plan['path'], language=plan['language'], image=plan['image'], checks=plan['checks'],
                   test_paths=plan['test_paths'], framework=plan['framework'], manager=plan['manager'], prepared=True,
                   configuration_paths=plan.get('configuration_paths', []))


def test_paths(package):
    directory = Path(package.path) / package.test_paths[0]
    suffix = '.py' if package.language == 'python' else '.cpp' if package.language == 'cpp' else '.test.js'
    return [(directory / ('test_agent_' + kind + suffix)).as_posix() for kind in ('challenge', 'preservation', 'reproduction')]


def test_command(package, path):
    safe_path(path)
    relative = Path(path).relative_to(package.path).as_posix()
    if package.language == 'cpp':
        return ['sre-check', 'cpp-test', relative]
    if package.language == 'python':
        if package.framework == 'unittest':
            file = Path(relative)
            return ['python', '-m', 'unittest', 'discover', '-s', file.parent.as_posix(), '-p', file.name]
        return ['python', '-m', 'pytest', relative]
    if package.framework == 'node':
        return ['node', '--test', relative]
    if package.framework == 'mocha':
        return ['npm', 'exec', '--offline', '--', 'mocha', relative] if package.manager == 'npm' else [package.manager, 'exec', 'mocha', relative]
    executable = 'vitest' if package.framework == 'vitest' else 'jest'
    if package.manager == 'npm':
        return ['npm', 'exec', '--offline', '--', executable, 'run' if executable == 'vitest' else '--runInBand', relative]
    if package.manager == 'pnpm':
        return ['pnpm', 'exec', executable, 'run' if executable == 'vitest' else '--runInBand', relative]
    return ['yarn', 'exec', executable, 'run' if executable == 'vitest' else '--runInBand', relative]


def classify_execution(result, package):
    code, output = result['code'], result['output']
    if code < 0:
        return 'timeout'
    if code in (137, 143) or re.search(r'\bEAGAIN\b|\bENOMEM\b|heap out of memory|Out of memory', output, re.IGNORECASE):
        return 'environment'
    if re.search(r'collected 0 items|Ran 0 tests|No tests were found|No tests found|# tests 0\b', output, re.IGNORECASE):
        return 'no_tests'
    if code == 0:
        return 'passed'
    if re.search(r'No module named|ModuleNotFoundError|Cannot find module|command not found|Could not find.*(?:package|compiler)|Could NOT find|ENOTFOUND|ECONNREFUSED|ConnectionError|fetch failed', output, re.IGNORECASE):
        return 'environment'
    if re.search(r'AssertionError|assertion|FAIL\b|FAILED\b|Error:|error:|Traceback|Exception|segmentation|Aborted|TypeError|KeyError|ZeroDivisionError', output, re.IGNORECASE):
        return 'defect'
    return 'unclassified_failure'


def failure_marker(output):
    candidates = [line.strip() for line in output.splitlines() if re.search(r'AssertionError|error:|TypeError|KeyError|ZeroDivisionError|FAILED|FAIL\b|Assertion.*failed|assertion.*failed|Exception', line)]
    if not candidates:
        return ''
    line = re.sub(r'\x1b\[[0-9;]*m', '', candidates[0])
    marker = re.search(r'(?:AssertionError|error:|TypeError|KeyError|ZeroDivisionError|FAILED|FAIL\b|Assertion.*failed|assertion.*failed|Exception).*', line)
    return (marker.group(0) if marker else line)[:150]


def failure_excerpt(output, maximum=5000):
    """Keep the failing section rather than allowing passing-test lists to hide it."""
    marker = failure_marker(output)
    position = output.find(marker) if marker else -1
    if position >= 0:
        start = max(0, position - 500)
        result = output[start:start + maximum]
        if start + maximum < len(output):
            result += '\n[additional output omitted; full output is in the baseline artifact]'
        return result
    from .agents import excerpt
    return excerpt(output, maximum)
