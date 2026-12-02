import asyncio

import httpx
import pytest

from src.repair.analysis import RepositoryAnalyser
from src.repair.analysis_models import ImportRequest
from src.repair.api import create_app
from src.repair.queue_lifecycle import WorkCancelled
from src.repair.service import RepairService
from src.repair.store import Store


def test_focus_keeps_groq_request_and_preserves_hidden_approval_and_artifacts(tmp_path):
    store = Store(tmp_path / 'state.db')
    store.save_connection({'id': 'svelte', 'full_name': 'sveltejs/svelte', 'watch': True})
    active = store.create_job('analysis', {'repository_id': 'svelte', 'status': 'RUNNING'})
    duplicate = store.create_job('import', {'url': 'Aadi546/chat-dashboard', 'model_provider': 'ollama'})
    kept = store.create_job('import', {'url': 'Aadi546/chat-dashboard', 'model_provider': 'groq', 'cloud_allowed': True})
    prior = store.enqueue('demo/node-service', 'a' * 40, 'demo', 'old', {})
    store.update(prior['id'], status='AWAITING_APPROVAL', candidate={'hash': 'exact-approved-patch'})
    artifact = tmp_path / 'patch.diff'
    artifact.write_text('saved exact patch')
    store.focus_request(kept['id'])
    assert [j['id'] for j in store.jobs(include_archived=False)] == [kept['id']]
    assert store.job(duplicate['id'])['status'] == 'CANCELLED'
    assert store.job(active['id'])['status'] == 'CANCEL_REQUESTED'
    assert store.connections(include_archived=False) == []
    assert store.connection('svelte')['watch'] is False
    assert store.incidents(include_archived=False) == []
    assert store.incident(prior['id'])['candidate']['hash'] == 'exact-approved-patch'
    assert store.incident(prior['id'])['status'] == 'AWAITING_APPROVAL'
    assert artifact.read_text() == 'saved exact patch'
    store.recover()
    assert store.job(active['id'])['status'] == 'CANCELLED'
    assert store.claim_job()['id'] == kept['id']
    assert store.claim_job() is None


def test_archived_repository_cannot_requeue_from_a_stale_watcher(tmp_path):
    service = RepairService(tmp_path)
    stale = service.store.save_connection({'id': 'repo', 'full_name': 'a/b', 'watch': True})
    service.store.archive_repository('a/b')
    service.store.save_connection(stale)
    assert service.store.connection('repo')['watch'] is False
    assert service.store.connection('repo')['archived'] is True
    analyser = RepositoryAnalyser(service, source_factory=lambda: pytest.fail('Archived watch must not run'))
    analyser.poll()
    with pytest.raises(WorkCancelled):
        service.store.create_job('analysis', {'repository_id': 'repo'})
    with pytest.raises(WorkCancelled):
        service.store.enqueue('a/b', 'a' * 40, 'manual', 'new', {})
    service.store.archive_repository('a/b', False)
    assert service.store.connection('repo')['watch'] is False
    assert service.store.create_job('analysis', {'repository_id': 'repo'})['status'] == 'QUEUED'


def test_cancel_during_import_prevents_downstream_analysis(tmp_path):
    service = RepairService(tmp_path)
    class Source:
        def resolve(self, url, ref):
            service.store.cancel_job(job['id'])
            return {'full_name': url, 'sha': 'a' * 40}
    analyser = RepositoryAnalyser(service, source_factory=Source)
    job = analyser.queue_import(ImportRequest(url='a/b'))
    assert analyser.work_once()
    assert service.store.job(job['id'])['status'] == 'CANCELLED'
    assert service.store.jobs('analysis') == []
    assert service.store.connections() == []


def test_cancelled_parent_cannot_commit_children_or_consume_model_allowance(tmp_path):
    store = Store(tmp_path / 'state.db')
    job = store.create_job('analysis', {'url': 'a/b', 'model_calls': 0})
    store.cancel_job(job['id'])
    with pytest.raises(WorkCancelled):
        store.create_job('analysis', {'url': 'a/b', 'parent_job_id': job['id']})
    with pytest.raises(WorkCancelled):
        store.enqueue('a/b', 'a' * 40, 'discovery', 'child', {'analysis_id': job['id']})
    with pytest.raises(WorkCancelled):
        store.reserve_call(job['id'], 100)
    with pytest.raises(WorkCancelled):
        store.update_job(job['id'], status='COMPLETED')
    assert store.job(job['id'])['model_calls'] == 0


def test_cancel_and_history_endpoints_are_authenticated_and_reversible(tmp_path, monkeypatch):
    monkeypatch.setenv('REPAIR_API_TOKEN', 'local-secret')
    service = RepairService(tmp_path)
    job = service.store.create_job('import', {'url': 'a/b'})
    app = create_app(service=service)
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://local') as client:
            headers = {'Authorization': 'Bearer local-secret'}
            assert (await client.post('/jobs/' + job['id'] + '/cancel')).status_code == 401
            assert (await client.put('/jobs/' + job['id'] + '/archive', json={'archived': True}, headers=headers)).status_code == 409
            assert (await client.post('/jobs/' + job['id'] + '/cancel', headers=headers)).json()['status'] == 'CANCELLED'
            assert (await client.put('/jobs/' + job['id'] + '/archive', json={'archived': True}, headers=headers)).status_code == 200
            assert (await client.get('/repository-imports', headers=headers)).json() == []
            assert len((await client.get('/repository-imports?include_archived=true', headers=headers)).json()) == 1
            assert (await client.post('/jobs/' + job['id'] + '/resume', headers=headers)).status_code == 409
            restored = await client.put('/jobs/' + job['id'] + '/archive', json={'archived': False}, headers=headers)
            assert restored.json()['status'] == 'CANCELLED'
            assert len((await client.get('/repository-imports', headers=headers)).json()) == 1
    asyncio.run(scenario())
