import io
import json
import zipfile

import httpx
import pytest

from src.repair.agents import ModelGateway, fit_context
from src.repair.analysis import RepositoryAnalyser
from src.repair.analysis_models import ImportRequest
from src.repair.models import Diagnosis, Edit, Package, RepositoryProfile
from src.repair.public_github import PublicGitHub
from src.repair.runtime import apply_edits, changes
from src.repair.service import RepairService

SHA = 'a' * 40


def test_public_archive_never_forwards_token_to_codeload(tmp_path):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w') as archive:
        archive.writestr('root/src/main.py', 'print(1)')
        archive.writestr('root/.env', 'token=not-for-models')
        archive.writestr('root/data/fixture.txt', 'tracked fixtures must remain available to tests')
    def handler(request):
        if request.url.host == 'api.github.com':
            assert request.headers['Authorization'] == 'Bearer secret'
            return httpx.Response(302, headers={'Location': 'https://codeload.github.com/a/b/zip/' + SHA})
        assert request.url.host == 'codeload.github.com'
        assert 'authorization' not in request.headers
        return httpx.Response(200, content=data.getvalue())
    source = PublicGitHub(client=httpx.Client(transport=httpx.MockTransport(handler)), authenticated=False)
    source.auth_checked, source.token = True, 'secret'
    root = tmp_path / 'source'
    coverage = source.snapshot('a/b', SHA, root)
    assert coverage['partial'] is False
    assert (root / 'src/main.py').exists()
    assert (root / 'data/fixture.txt').exists()
    assert not (root / '.env').exists()


def test_renamed_public_repository_follows_only_github_api_redirects():
    paths = []
    def handler(request):
        paths.append(request.url.path)
        if request.url.path == '/repos/old/repo':
            return httpx.Response(301, headers={'Location': 'https://api.github.com/repositories/123'})
        return httpx.Response(200, json={'full_name': 'new/repo'})
    source = PublicGitHub(client=httpx.Client(transport=httpx.MockTransport(handler)), authenticated=False)
    assert source.request('GET', '/repos/old/repo').json()['full_name'] == 'new/repo'
    assert paths == ['/repos/old/repo', '/repositories/123']


def test_partial_snapshot_never_prepares_or_queues_repairs(tmp_path):
    from tests.platform.test_public_v3 import Gateway, Source
    class Partial(Source):
        def snapshot(self, repo, sha, root):
            super().snapshot(repo, sha, root)
            (root.parent / 'snapshot.coverage.json').write_text(json.dumps({'partial': True, 'reason': 'Large repository file budget'}))
    class NoBuilder:
        def prepare(self, *args):
            raise AssertionError('Partial source must never execute')
    service = RepairService(tmp_path, gateway=Gateway())
    analyser = RepositoryAnalyser(service, source_factory=Partial, builder=NoBuilder())
    imported = analyser.queue_import(ImportRequest(url='a/b'))
    analyser.work_once()
    analyser.work_once()
    result = service.store.job(service.store.job(imported['id'])['analysis_id'])
    assert result['status'] == 'ANALYSIS_ONLY'
    assert result['coverage']['snapshot']['partial'] is True
    assert not result['incidents']


def test_watcher_deduplicates_real_event_id_and_does_not_rescan_initial_head(tmp_path):
    from tests.platform.test_public_v3 import Source
    class Watched(Source):
        def request(self, method, path, **kwargs):
            assert method == 'GET'
            if '/actions/runs' in path:
                assert kwargs['params']['created'].startswith('>=')
                return httpx.Response(200, json={'workflow_runs': [{'id': 9, 'head_sha': SHA, 'run_attempt': 2}]})
            return httpx.Response(200, json=[{'number': 3, 'updated_at': '2026-11-19', 'labels': [{'name': 'type:bug'}]}])
    service = RepairService(tmp_path)
    service.store.save_connection({'id': 'connection', 'full_name': 'a/b', 'branch': 'trunk', 'sha': SHA, 'watch': False})
    analyser = RepositoryAnalyser(service, source_factory=Watched)
    analyser.watch('connection', True)
    analyser.poll()
    connection = service.store.connection('connection')
    connection['next_poll'] = 0
    service.store.save_connection(connection)
    analyser.poll()
    jobs = service.store.jobs('analysis')
    assert len(jobs) == 2
    assert {j.get('workflow_run_id') for j in jobs} == {None, 9}


def test_groq_is_explicit_and_records_model_usage_without_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv('GROQ_API_KEY', 'secret-groq-token')
    monkeypatch.setenv('GROQ_MODEL', 'configured-free-model')
    monkeypatch.setenv('REPAIR_FREE_TIER_CONFIRMED', 'true')
    service = RepairService(tmp_path)
    item = service.store.enqueue('a/b', SHA, 'manual', 'case', {})
    profile = RepositoryProfile(source='github_public', full_name='a/b', allowed_paths=['src'], cloud_allowed=True, model_provider='groq',
        packages=[Package(language='python', image='image', checks=[['pytest']], test_paths=['tests'])])
    calls = []
    def handler(request):
        calls.append(request)
        assert request.headers['Authorization'] == 'Bearer secret-groq-token'
        return httpx.Response(200, json={'choices': [{'message': {'content': '{"classification":"application","summary":"Actual finding","queries":[],"evidence":[]}'}}], 'usage': {'prompt_tokens': 10, 'completion_tokens': 5}})
    gateway = ModelGateway(service.store, httpx.Client(transport=httpx.MockTransport(handler)))
    assert gateway.ask(item['id'], profile, 'triage', {}, Diagnosis).classification == 'application'
    assert service.store.incident(item['id'])['input_tokens'] == 10
    assert 'secret-groq-token' not in json.dumps(service.store.events(item['id']))
    with pytest.raises(RuntimeError, match='cloud inference'):
        gateway.ask(item['id'], profile.model_copy(update={'cloud_allowed': False}), 'triage', {}, Diagnosis)
    assert len(calls) == 1


def test_groq_short_rate_wait_is_bounded_and_every_retry_is_reserved(tmp_path, monkeypatch):
    monkeypatch.setenv('GROQ_API_KEY', 'secret-groq-token')
    monkeypatch.setenv('REPAIR_FREE_TIER_CONFIRMED', 'true')
    waits, calls = [], []
    monkeypatch.setattr('src.repair.agents.time.sleep', waits.append)
    service = RepairService(tmp_path)
    item = service.store.enqueue('a/b', SHA, 'manual', 'rate-case', {}, workflow_version=3)
    profile = RepositoryProfile(source='github_public', full_name='a/b', policy_version=3, allowed_paths=['.'],
        cloud_allowed=True, model_provider='groq', model_name='openai/gpt-oss-120b',
        packages=[Package(language='python', image='image', checks=[['pytest']], test_paths=['tests'])])
    def handler(request):
        calls.append(request)
        body = json.loads(request.content)
        assert body['reasoning_format'] == 'hidden'
        assert body['max_completion_tokens'] == 2048
        if len(calls) <= 2:
            return httpx.Response(429, headers={'retry-after': '2'})
        return httpx.Response(200, json={'choices': [{'message': {'content': '{"classification":"application","summary":"Observed defect","queries":[],"evidence":[]}'}}]})
    gateway = ModelGateway(service.store, httpx.Client(transport=httpx.MockTransport(handler)))
    gateway.ask(item['id'], profile, 'triage', {}, Diagnosis)
    assert waits == [3, 3]
    assert service.store.incident(item['id'])['model_calls'] == 3
    assert 'secret-groq-token' not in json.dumps(service.store.events(item['id']))


def test_cloud_permission_is_checked_before_import_is_queued(tmp_path, monkeypatch):
    service = RepairService(tmp_path)
    analyser = RepositoryAnalyser(service)
    with pytest.raises(ValueError, match='permission'):
        analyser.queue_import(ImportRequest(url='a/b', model_provider='groq'))
    monkeypatch.setenv('GROQ_API_KEY', 'configured-secret')
    monkeypatch.setenv('GROQ_MODEL', 'openai/gpt-oss-120b')
    monkeypatch.setenv('REPAIR_FREE_TIER_CONFIRMED', 'true')
    job = analyser.queue_import(ImportRequest(url='a/b', model_provider='groq', cloud_allowed=True))
    assert job['model_provider'] == 'groq' and job['cloud_allowed']
    assert 'configured-secret' not in json.dumps(job)


def test_application_config_is_explicit_validated_and_included_in_diff(tmp_path):
    profile = RepositoryProfile(source='github_public', full_name='a/b', policy_version=3, allowed_paths=['.'],
        packages=[Package(language='python', image='image', checks=[['pytest']], test_paths=['tests'], configuration_paths=['config/app.json'])])
    baseline, candidate = tmp_path / 'before', tmp_path / 'after'
    for root in (baseline, candidate):
        (root / 'config').mkdir(parents=True)
        (root / 'config/app.json').write_text('{"timeout":0}')
    apply_edits(candidate, [Edit(path='config/app.json', before='0', after='10')], profile, source_only=True)
    files, _ = changes(baseline, candidate, ['config/app.json'])
    assert files == {'config/app.json': '{"timeout":10}'}
    with pytest.raises(ValueError):
        apply_edits(candidate, [Edit(path='config/app.json', before='10', after='invalid')], profile, source_only=True)
    with pytest.raises(ValueError):
        apply_edits(candidate, [Edit(path='.github/workflows/test.yml', after='malicious')], profile, source_only=True)


def test_context_budget_keeps_valid_json_and_exact_evidence_identifiers():
    context = {'evidence': [{'id': str(i), 'source': f'src/{i}.py:1', 'content': 'x' * 10000} for i in range(20)]}
    result = fit_context(context, maximum=6000)
    assert len(json.dumps(result)) <= 6000
    assert result['evidence'][0]['source'] == 'src/0.py:1'
    assert json.loads(json.dumps(result)) == result


def test_context_retains_small_original_contracts_before_redundant_logs():
    contract = 'first contract\n' + 'preserve edge input\n' * 100 + 'last contract'
    context = {'original_test_contracts': [{'path': 'test.js', 'content': contract}],
        'source_files': {'index.js': 'function existingSource() {}'},
        'evidence': [{'source': f'log:{i}', 'content': 'passing log\n' * 1000} for i in range(12)]}
    result = fit_context(context, maximum=6000)
    assert len(json.dumps(result)) <= 6000
    assert result['original_test_contracts'][0]['content'] == contract


def test_diagnostic_tool_can_only_add_tests_and_caches_exact_execution(tmp_path):
    from src.repair.models import Execution
    from src.repair.team_models import ToolAction
    from src.repair.team_tools import PublicTeamTools
    class Runner:
        calls = 0
        def execute(self, root, package, command):
            self.calls += 1
            assert (root / 'app.py').read_text() == 'value = 1'
            assert command[:3] == ['python', '-m', 'pytest']
            assert (root / command[3]).read_text() == 'def test_probe(): assert True'
            return Execution(command=command, code=0, output='1 passed')
    runner = Runner()
    service = RepairService(tmp_path / 'state', runner=runner)
    baseline = tmp_path / 'baseline'
    baseline.mkdir()
    (baseline / 'app.py').write_text('value = 1')
    profile = RepositoryProfile(source='github_public', full_name='a/b', policy_version=3, allowed_paths=['.'],
        packages=[Package(language='python', framework='pytest', prepared=True, image='immutable', checks=[['python', '-m', 'pytest']], test_paths=['tests'])])
    tools = PublicTeamTools(service, profile, baseline, SHA)
    action = ToolAction(action='run_diagnostic', package_index=0, test_code='def test_probe(): assert True', explanation='Test one condition')
    one, two = tools.execute(action), tools.execute(action)
    assert one.error is None and two.error is None
    assert runner.calls == 1
    assert json.loads(one.evidence[0].content)['execution']['code'] == 0
    assert not (baseline / 'tests').exists()
    assert tools.execute(action.model_copy(update={'package_index': 999})).error
    assert tools.execute(action.model_copy(update={'test_code': 'invalid syntax !'})).error


def test_passing_output_does_not_hide_the_failing_assertion():
    from src.repair.adapters import failure_excerpt
    from src.repair.agents import bounded_context
    output = ('passed case\n' * 2000) + 'AssertionError: true == false\nactual true; expected false'
    assert 'AssertionError' in failure_excerpt(output)
    assert 'expected false' in bounded_context({'output': output})['output']


def test_root_level_original_tests_are_protected(tmp_path):
    from src.repair.adapters import detect_projects
    from src.repair.runtime import is_test
    (tmp_path / 'package.json').write_text('{"scripts":{"test":"mocha"},"devDependencies":{"mocha":"2"}}')
    (tmp_path / 'test.js').write_text('describe("contract", function() {});')
    plan = detect_projects(tmp_path)[0]
    assert 'test.js' in plan['test_paths']
    profile = RepositoryProfile(source='github_public', full_name='a/b', allowed_paths=['.'], policy_version=3,
        packages=[Package(language='node', image='image', checks=[['npm','test']], test_paths=plan['test_paths'])])
    assert is_test(profile, 'test.js')
    with pytest.raises(ValueError, match='cannot weaken'):
        apply_edits(tmp_path, [Edit(path='test.js', before='describe', after='skip')], profile, source_only=True)
