import asyncio
import json
import sqlite3
from pathlib import Path

import httpx
import pytest

from src.repair.adapters import classify_execution, detect_projects
from src.repair.adapters import test_command as command_for_test
from src.repair.analysis import RepositoryAnalyser
from src.repair.analysis_models import (
    DiscoveryAssessment,
    DiscoveryQueries,
    ImportRequest,
)
from src.repair.api import create_app
from src.repair.models import Package
from src.repair.public_github import PublicGitHub, repository_name
from src.repair.service import RepairService
from src.repair.store import Store

SHA = 'a' * 40


@pytest.mark.parametrize('value', ['https://evil.test/o/r', 'https://github.com@evil.test/o/r', 'https://github.com/o/r?token=x', '../repo', 'a/b/c', 'file:///x', 'https://github.com/o/../'])
def test_public_url_rejects_non_repository_destinations(value):
    with pytest.raises(ValueError):
        repository_name(value)


def test_public_read_does_not_require_installation_and_rate_limits_pause():
    requests = []
    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(200, json={'ok': True})
        return httpx.Response(403, headers={'x-ratelimit-remaining': '0', 'retry-after': '60'})
    source = PublicGitHub(client=httpx.Client(transport=httpx.MockTransport(handler)), authenticated=False)
    assert source.request('GET', '/repos/a/b').json()['ok']
    assert 'authorization' not in requests[0].headers
    with pytest.raises(RuntimeError, match='quota paused'):
        source.request('GET', '/repos/a/b')
    with pytest.raises(RuntimeError, match='quota paused'):
        source.request('GET', '/repos/a/b')
    assert len(requests) == 2


def test_detect_monorepo_frameworks_and_cpp(tmp_path):
    (tmp_path / 'frontend').mkdir()
    (tmp_path / 'frontend/package.json').write_text(json.dumps({'scripts': {'test': 'vitest run', 'build': 'tsc'}, 'devDependencies': {'vitest': '^2'}, 'packageManager': 'pnpm@10.11.0'}))
    (tmp_path / 'backend/tests').mkdir(parents=True)
    (tmp_path / 'backend/pyproject.toml').write_text('[project]\nname="example"\nversion="1"\ndependencies=["pytest"]\n')
    (tmp_path / 'backend/tests/test_x.py').write_text('def test_x(): assert True')
    (tmp_path / 'native').mkdir()
    (tmp_path / 'native/CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.16)')
    plans = {p['language']: p for p in detect_projects(tmp_path)}
    assert plans['node']['framework'] == 'vitest'
    assert plans['node']['manager'] == 'pnpm'
    assert plans['python']['framework'] == 'pytest'
    assert plans['cpp']['framework'] == 'ctest'
    assert all(p['verification_scope'] for p in plans.values())


def test_framework_specific_challenge_commands_and_native_exit_codes():
    package = Package(language='node', image='sha256:test', checks=[['pnpm', 'test']], test_paths=['tests'], framework='vitest', manager='pnpm')
    assert command_for_test(package, 'tests/new.test.js') == ['pnpm', 'exec', 'vitest', 'run', 'tests/new.test.js']
    native = package.model_copy(update={'language': 'cpp'})
    assert classify_execution({'code': 8, 'output': 'The following tests FAILED: arithmetic'}, native) == 'defect'
    assert classify_execution({'code': 2, 'output': 'ModuleNotFoundError: package'}, package) == 'environment'
    assert classify_execution({'code': 0, 'output': 'No tests were found'}, package) == 'no_tests'


class Source:
    @property
    def coverage(self):
        return {'commits': {'indexed': 1, 'limited': False}}
    def resolve(self, name, ref=None):
        return {'full_name': name, 'sha': SHA, 'branch': 'trunk', 'default_branch': 'trunk', 'languages': {'Python': 1},
                'commit_time': '2026-01-01T00:00:00Z', 'url': 'https://github.com/' + name}

    def snapshot(self, repo, sha, root):
        (root / 'README.md').write_text('This repository implements a function returning a greeting.')
        (root / 'main.py').write_text('def hello(): return "hello"')

    def historical_records(self, cutoff):
        return [{'source': 'history:' + SHA, 'content': 'Add greeting', 'timestamp': cutoff}]


class Builder:
    def prepare(self, root, plans, sha, event_id):
        return plans


class Gateway:
    def ask(self, identifier, profile, role, context, schema):
        if schema is DiscoveryQueries:
            return DiscoveryQueries(queries=['hello'], explanation='Inspect greeting contract')
        return DiscoveryAssessment(summary='No confirmed defect found in the available evidence', findings=[], limitations=['No executable test suite'])


def test_import_and_analysis_are_durable_and_do_not_invent_runtime_profiles(tmp_path):
    service = RepairService(tmp_path, gateway=Gateway())
    analyser = RepositoryAnalyser(service, source_factory=Source, builder=Builder())
    job = analyser.queue_import(ImportRequest(url='https://github.com/actual/repo'))
    assert service.store.profiles() == []
    assert analyser.work_once()
    imported = service.store.job(job['id'])
    assert imported['status'] == 'COMPLETED'
    assert service.store.connection(imported['repository_id'])['branch'] == 'trunk'
    assert analyser.work_once()
    analysis = service.store.job(imported['analysis_id'])
    assert analysis['status'] == 'ANALYSIS_ONLY'
    assert analysis['result'] == 'NO_CONFIRMED_DEFECT'
    assert analysis['incidents'] == []
    assert service.store.profiles() == []
    assert service.store.events(analysis['id'])


def test_migration_snapshots_pending_profile_and_does_not_reset_schema(tmp_path):
    store = Store(tmp_path / 'state.db')
    from src.repair.models import RepositoryProfile
    profile = RepositoryProfile(full_name='a/b', installation_id=1, allowed_paths=['src'], packages=[Package(language='python', image='old', checks=[['pytest']], test_paths=['tests'])])
    store.save_profile(profile)
    item = store.enqueue('a/b', SHA, 'manual', 'old', {})
    store.update(item['id'], status='AWAITING_APPROVAL')
    with store.connect() as db:
        db.execute('PRAGMA user_version=2')
    reopened = Store(tmp_path / 'state.db')
    assert reopened.incident(item['id'])['profile_snapshot']['packages'][0]['image'] == 'old'
    assert reopened.incident(item['id'])['status'] == 'AWAITING_APPROVAL'
    assert Path(str(store.path) + '.v2-backup').exists()
    with sqlite3.connect(store.path) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 3


def test_api_import_is_async_authenticated_and_event_cursor_is_exclusive(tmp_path, monkeypatch):
    monkeypatch.setenv('REPAIR_API_TOKEN', 'private-local-token')
    service = RepairService(tmp_path)
    app = create_app(service=service)
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://local') as client:
            assert (await client.post('/repository-imports', json={'url': 'a/b'})).status_code == 401
            headers = {'Authorization': 'Bearer private-local-token'}
            response = await client.post('/repository-imports', json={'url': 'a/b'}, headers=headers)
            assert response.status_code == 202
            item = response.json()
            assert item['status'] == 'QUEUED'
            assert (await client.get('/repository-imports/' + item['id'], headers=headers)).status_code == 200
            assert service.store.connections() == []
            analysis = service.store.create_job('analysis', {'repository_id': 'connection', 'workflow_version': 3})
            service.store.event(analysis['id'], 'first', {})
            service.store.event(analysis['id'], 'second', {})
            first = (await client.get('/analyses/' + analysis['id'] + '/events?limit=1', headers=headers)).json()
            second = (await client.get('/analyses/' + analysis['id'] + '/events?after=' + str(first[0]['seq']), headers=headers)).json()
            assert [e['kind'] for e in first + second] == ['first', 'second']
    asyncio.run(run())


def test_semantic_hit_can_out_rank_lexical_hits_and_repo_isolation(tmp_path):
    from src.repair.index import EvidenceIndex
    index = EvidenceIndex(tmp_path / 'index.db')
    root = tmp_path / 'source'
    root.mkdir()
    for number in range(5):
        (root / f'noise{number}.py').write_text('keyword = 1')
    (root / 'semantic.py').write_text('conceptual_answer = 42')
    index.build('a/b', SHA, root)
    class Collection:
        def count(self): return 10
        def query(self, **kwargs):
            assert kwargs['where'] == {'sha': SHA}
            return {'metadatas': [[{'path': 'semantic.py', 'line': 1}]], 'documents': [['conceptual_answer = 42']]}
    class Encoder:
        def encode(self, value): return [[1.0]]
    index.semantic, index.encoder = True, Encoder()
    index.collections['a/b'] = Collection()
    hits = index.search('a/b', SHA, ['keyword'], limit=2)
    assert any(h['source'] == 'semantic.py:1' for h in hits)


def test_workbench_has_no_token_field(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv('REPAIR_API_TOKEN', 'private-local-token')
    monkeypatch.setattr('src.repair.dashboard_client.call_api', lambda method, path, **kwargs: {'connected': False, 'cli_installed': True} if path == '/github/connection' else [])
    app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / 'dashboard/app.py')).run(timeout=20)
    assert not app.exception
    assert any(w.label == 'Public GitHub repository URL' for w in app.text_input)
    assert all(w.value != 'private-local-token' for w in app.text_input)
