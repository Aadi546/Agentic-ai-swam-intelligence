"""CI demo gates, isolated sessions and exact repair approval boundaries."""
from pathlib import Path

import httpx
import pytest

from src.repair.analysis import RepositoryAnalyser
from src.repair.ci_demo import CIDemo
from src.repair.models import Execution
from src.repair.service import RepairService


class CheckRunner:
    """Only a unit-test double; live acceptance uses real Podman instead."""
    def execute(self, root, package, command):
        source = (Path(root) / 'src/service.py').read_text()
        broken = '    rate = tax_rate\n' in source
        return Execution(command=command, code=1 if broken else 0,
                         output='FAILED tests/test_checkout.py::test_guest_checkout - TypeError' if broken else '6 passed')


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setattr('src.repair.environments.EnvironmentBuilder.base', lambda self, language: 'test-python-image')
    service = RepairService(tmp_path, runner=CheckRunner())
    demo = CIDemo(service)
    demo.create()
    RepositoryAnalyser(service).work_once()
    return demo


def perform(demo, operation, **kwargs):
    demo.action(demo.current()['id'], operation, **kwargs)
    RepositoryAnalyser(demo.service).work_once()
    return demo.current()


def test_real_git_contributions_and_server_side_merge_gate(demo):
    initial = demo.current()
    assert initial['baseline']['passed']
    assert perform(demo, 'submit_B')['job']['status'] == 'BLOCKED'
    a = perform(demo, 'submit_A')
    assert a['contributions']['A']['check']['passed']
    perform(demo, 'merge_A')
    b = perform(demo, 'submit_B')
    main = b['main_sha']
    assert b['contributions']['A']['status'] == 'MERGED'
    assert b['contributions']['B']['status'] == 'FAILED'
    blocked = perform(demo, 'merge_B')
    assert blocked['job']['status'] == 'BLOCKED'
    assert 'Merge blocked' in blocked['job']['error']
    assert blocked['main_sha'] == main
    assert demo.git(demo.repository(blocked), 'rev-parse', 'main') == main


def test_duplicate_clicks_reset_and_retired_session(demo):
    s = demo.current()
    first = demo.action(s['id'], 'submit_A')['job_id']
    assert demo.action(s['id'], 'submit_A')['job_id'] == first
    next_session = demo.create(reset=True)
    assert next_session['id'] != s['id']
    assert demo.store.job(first)['status'] == 'CANCELLED'
    with pytest.raises(RuntimeError, match='reset'):
        demo.action(s['id'], 'submit_A')
    RepositoryAnalyser(demo.service).work_once()
    assert demo.current()['baseline']['passed']


def test_green_check_is_invalid_after_main_changes(demo):
    s = perform(demo, 'submit_A')
    root = demo.repository(s)
    demo.git(root, 'checkout', 'main')
    (root / 'README.md').write_text('Main changed while the contribution was being reviewed')
    demo.commit(root, 'Change main independently')
    s = perform(demo, 'merge_A')
    assert s['job']['status'] == 'BLOCKED'
    assert 'current source and main' in s['job']['error']


def test_incident_pins_developer_b_and_requires_cloud_consent(demo):
    for op in ('submit_A', 'merge_A', 'submit_B'):
        perform(demo, op)
    with pytest.raises(ValueError, match='permission'):
        perform(demo, 'investigate', provider='groq')
    s = perform(demo, 'investigate')
    incident = s['incident']
    assert incident['workflow_version'] == 3
    assert incident['sha'] == s['contributions']['B']['sha']
    assert incident['sha'] != s['main_sha']
    profile = demo.service.profile_for(incident)
    assert profile.source == 'local'
    assert demo.service.source_for(profile).head(profile) == incident['sha']
    assert profile.model_provider == 'ollama'
    assert not profile.cloud_allowed
    with pytest.raises(ValueError, match='Wait'):
        demo.action(s['id'], 'apply')
    demo.create(reset=True)
    assert demo.store.incident(incident['id'])['status'] == 'CANCELLED'


def test_approved_repair_retests_and_preserves_developer_a(demo):
    from src.repair.local_repository import LocalRepository
    from src.repair.models import ApprovalDecision, digest
    for op in ('submit_A', 'merge_A', 'submit_B', 'investigate'):
        s = perform(demo, op)
    incident = s['incident']
    profile = demo.service.profile_for(incident)
    frozen = Path(profile.local_root)
    before = (frozen / 'src/service.py').read_text()
    candidate = {'base_sha': incident['sha'], 'files': {'src/service.py': before.replace('    rate = tax_rate\n', '    rate = 0 if tax_rate is None else tax_rate\n')}, 'hash': digest('verified-test-candidate')}
    demo.store.update(incident['id'], status='AWAITING_APPROVAL', candidate=candidate)
    with pytest.raises(ValueError, match='Approve'):
        demo.action(s['id'], 'apply')
    wrong = ApprovalDecision(candidate_hash='wrong', base_sha=incident['sha'], approved=True)
    with pytest.raises(ValueError, match='Stale'):
        demo.action(s['id'], 'apply', decision=wrong.model_dump())
    # Model output is injected only in this boundary test; production cannot do this.
    publication = LocalRepository(profile).publish(profile, incident, candidate)
    demo.store.put('decision:' + incident['id'], {'approved': True, 'candidate_hash': candidate['hash'], 'base_sha': candidate['base_sha']})
    demo.store.update(incident['id'], status='PATCH_READY', publication=publication)
    s = perform(demo, 'apply')
    assert s['contributions']['B']['status'] == 'PASSED'
    s = perform(demo, 'merge_B')
    assert s['status'] == 'COMPLETED'
    root = demo.repository(s)
    assert 'shipping_cost' in (root / 'src/shipping.py').read_text()
    assert '0 if tax_rate is None' in (root / 'src/service.py').read_text()


def test_ci_api_authentication_and_no_github_calls(demo, monkeypatch):
    import asyncio

    from src.repair.api import create_app
    monkeypatch.setenv('REPAIR_API_TOKEN', 'test-only')
    app = create_app(service=demo.service)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            assert (await client.get('/ci-demo')).status_code == 401
            client.headers['Authorization'] = 'Bearer test-only'
            response = await client.get('/ci-demo')
            assert response.status_code == 200
            assert response.json()['mode'] == 'local_demonstration'
            assert (await client.post('/ci-demo/../../actions', json={'operation': 'merge_B'})).status_code != 200
    asyncio.run(check())


def test_ci_page_is_separate_and_calls_no_analyser_endpoints(monkeypatch):
    from streamlit.testing.v1 import AppTest
    calls = []
    def backend(method, path, **kwargs):
        calls.append(path)
        if path == '/ci-demo':
            return None
        if path == '/github/connection':
            return {'connected': False}
        return []
    monkeypatch.setattr('src.repair.dashboard_client.call_api', backend)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / 'dashboard/app.py')).run()
    calls.clear()
    app.radio(key='workspace').set_value('CI Demo').run()
    assert not app.exception
    assert calls == ['/ci-demo']
    assert any(b.label == 'Start demo' for b in app.button)
    assert any('controlled local demonstration' in e.value for e in app.info)


@pytest.mark.parametrize('status', ['FAILED', 'AWAITING_APPROVAL', 'COMPLETED'])
def test_ci_page_failure_approval_and_completion_states(monkeypatch, status):
    from streamlit.testing.v1 import AppTest
    result = {'passed': True, 'sha': 'a' * 40, 'main_sha': 'b' * 40,
              'command': ['python', '-m', 'pytest', 'tests', '-q'], 'code': 0, 'output': '7 passed'}
    state = {'id': 'a' * 32, 'status': 'READY', 'main_sha': 'b' * 40,
             'baseline': result, 'job': {'status': 'COMPLETED'}, 'events': [],
             'contributions': {
                 'A': {'title': 'Shipping', 'status': 'MERGED', 'branch': 'developer-a', 'diff': '', 'check': result},
                 'B': {'title': 'Tax handling', 'status': 'FAILED', 'branch': 'developer-b', 'diff': '- old\n+ new',
                       'check': {**result, 'passed': False, 'code': 1, 'output': 'FAILED test_guest_checkout'}}}}
    if status != 'FAILED':
        state['incident'] = {'id': 'c' * 32, 'status': 'AWAITING_APPROVAL', 'model_calls': 9,
                             'candidate': {'summary': 'Handle missing tax', 'diff': '- bug\n+ fix', 'hash': 'exact-patch', 'base_sha': 'a' * 40},
                             'selection': {'selected_author': 'A', 'converged': True}}
    if status == 'COMPLETED':
        state['status'] = 'COMPLETED'
        state['contributions']['B'].update(status='MERGED', applied_hash='exact-patch', check=result)
        state['incident']['status'] = 'PATCH_READY'
    def backend(method, path, **kwargs):
        return state if path == '/ci-demo' else {'connected': False} if path == '/github/connection' else []
    monkeypatch.setattr('src.repair.dashboard_client.call_api', backend)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / 'dashboard/app.py')).run(timeout=20)
    app.radio(key='workspace').set_value('CI Demo').run(timeout=20)
    assert not app.exception
    if status == 'FAILED':
        assert next(b for b in app.button if b.label == 'Merge Developer B').disabled
        assert any(b.label == 'Investigate with agents' for b in app.button)
    elif status == 'AWAITING_APPROVAL':
        assert any(b.label == 'Approve repair and retest' for b in app.button)
    else:
        assert any('Demo complete' in e.value for e in app.success)
        assert not any('Apply approved repair' in b.label for b in app.button)
