from pathlib import Path

import httpx
import pytest

from src.repair.dashboard_client import call_api


def transport_client(monkeypatch, handler):
    real_client = httpx.Client
    def client(**kwargs):
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        return real_client(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr("src.repair.dashboard_client.httpx.Client", client)


def test_dashboard_auth_only_goes_to_fixed_local_backend(monkeypatch):
    monkeypatch.setenv("REPAIR_API_TOKEN", "server-only-secret")
    def handler(request):
        assert str(request.url) == "http://127.0.0.1:8000/incidents"
        assert request.headers["Authorization"] == "Bearer server-only-secret"
        return httpx.Response(200, json=[])
    transport_client(monkeypatch, handler)
    assert call_api("GET", "/incidents") == []


def test_dashboard_does_not_follow_redirect_with_token(monkeypatch):
    monkeypatch.setenv("REPAIR_API_TOKEN", "server-only-secret")
    calls = []
    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://untrusted.example/steal"})
    transport_client(monkeypatch, handler)
    with pytest.raises(httpx.HTTPStatusError):
        call_api("GET", "/incidents")
    assert calls == ["http://127.0.0.1:8000/incidents"]


def test_dashboard_explains_archived_import_conflict(monkeypatch):
    monkeypatch.setenv('REPAIR_API_TOKEN', 'server-only-secret')
    transport_client(monkeypatch, lambda request: httpx.Response(409,
        json={'detail': 'Repository is archived; restore it before starting new work'}))
    with pytest.raises(httpx.HTTPStatusError, match='Show archived history') as error:
        call_api('POST', '/repository-imports', json={'url': 'a/b'})
    assert 'Restore repository' in str(error.value)
    assert 'server-only-secret' not in str(error.value)


def test_archived_import_keeps_page_usable_and_can_restore_then_import(monkeypatch):
    from streamlit.testing.v1 import AppTest
    state = {'archived': True, 'queued': False}
    def backend(method, path, **kwargs):
        if path == '/github/connection':
            return {'connected': False}
        repository = {'id': 'repo-id', 'full_name': 'a/b', 'archived': state['archived'],
            'url': 'https://github.com/a/b', 'sha': 'a' * 40, 'languages': {}, 'plans': [], 'watch': False}
        if method == 'POST' and path == '/repository-imports':
            if state['archived']:
                request = httpx.Request('POST', 'http://local/repository-imports')
                raise httpx.HTTPStatusError('Repository is archived', request=request,
                    response=httpx.Response(409, request=request))
            state['queued'] = True
            return {'id': 'new-import'}
        if method == 'PUT' and path == '/repository-connections/repo-id/archive':
            assert kwargs['json'] == {'archived': False}
            state['archived'] = False
            return repository
        if path == '/repository-connections?include_archived=true':
            return [repository]
        if path == '/repository-connections':
            return [] if state['archived'] else [repository]
        if path == '/repository-imports' and state['queued']:
            return [{'id': 'new-import', 'url': 'a/b', 'status': 'QUEUED'}]
        return []
    monkeypatch.setattr('src.repair.dashboard_client.call_api', backend)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / 'dashboard/app.py')).run(timeout=15)
    next(w for w in app.text_input if w.label == 'Public GitHub repository URL').set_value('https://github.com/a/b')
    next(b for b in app.button if b.label == 'Analyse repository').click().run()
    assert not app.exception
    assert any(t.label == 'Show archived history' for t in app.toggle)
    next(b for b in app.button if b.label == 'Restore a/b and analyse').click().run()
    assert not app.exception
    assert state == {'archived': False, 'queued': True}


@pytest.mark.parametrize("path", ["https://untrusted.example", "//untrusted.example", "\\untrusted.example"])
def test_dashboard_rejects_external_destination(monkeypatch, path):
    monkeypatch.setenv("REPAIR_API_TOKEN", "server-only-secret")
    with pytest.raises(ValueError, match="local API path"):
        call_api("GET", path)


def test_dashboard_has_no_credential_widget(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("REPAIR_API_TOKEN", "server-only-secret")
    monkeypatch.setattr("src.repair.dashboard_client.call_api", lambda method, path, **kwargs: [])
    app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / "dashboard/repositories.py")).run(timeout=15)
    assert not app.exception
    assert not any(widget.value == "server-only-secret" for widget in app.text_input)
    assert not any(widget.label in ("API token", "Local API") for widget in app.text_input)
    assert any("Backend authentication configured" in element.value for element in app.caption)


def test_workbench_does_not_schedule_idle_or_paused_refreshes(monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    intervals, fragment = [], st.fragment
    def observe_fragment(**kwargs):
        intervals.append(kwargs.get('run_every'))
        return fragment(**kwargs)
    monkeypatch.setattr(st, 'fragment', observe_fragment)
    monkeypatch.setattr('src.repair.dashboard_client.call_api', lambda method, path, **kwargs:
        {'connected': False} if path == '/github/connection' else [])
    app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / 'dashboard/app.py')).run(timeout=15)
    assert not app.exception
    assert intervals[-1] is None
    app.toggle[0].set_value(False).run()
    assert not app.exception
    assert intervals[-1] is None
    assert any('agents continue working' in item.value for item in app.caption)


def test_workbench_stops_timer_when_work_reaches_approval(monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    intervals, fragment, reads = [], st.fragment, []
    def observe_fragment(**kwargs):
        intervals.append(kwargs.get('run_every'))
        return fragment(**kwargs)
    def backend(method, path, **kwargs):
        assert method == 'GET'
        if path == '/github/connection':
            return {'connected': False}
        if path == '/incidents':
            reads.append(path)
            return [{'id': 'a' * 32, 'repo': 'a/b', 'sha': 'b' * 40, 'workflow_version': 3,
                'status': 'RUNNING' if len(reads) == 1 else 'AWAITING_APPROVAL'}]
        return []
    monkeypatch.setattr(st, 'fragment', observe_fragment)
    monkeypatch.setattr('src.repair.dashboard_client.call_api', backend)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / 'dashboard/app.py')).run(timeout=15)
    assert not app.exception
    assert '2s' in intervals
    assert intervals[-1] is None
    assert any('No active work' in item.value for item in app.caption)


def test_repository_selection_scopes_analysis_only_results_and_old_incidents(monkeypatch):
    from streamlit.testing.v1 import AppTest
    repos = [{'id': name, 'full_name': name, 'url': 'https://github.com/' + name,
        'sha': 'a' * 40, 'languages': {'Python': 10}, 'plans': []}
        for name in ('owner/spam_detector', 'pypa/sampleproject')]
    analyses = [{'id': 'spam-analysis', 'repository_id': 'owner/spam_detector',
        'full_name': 'owner/spam_detector', 'status': 'ANALYSIS_ONLY', 'stage': 'completed'},
        {'id': 'old-analysis', 'repository_id': 'pypa/sampleproject', 'full_name': 'pypa/sampleproject',
         'status': 'COMPLETED', 'stage': 'completed'}]
    old_incident = {'id': 'old-incident', 'repo': 'pypa/sampleproject', 'sha': 'b' * 40,
        'status': 'BLOCKED', 'workflow_version': 3, 'reason': 'Model budget exhausted'}
    def backend(method, path, **kwargs):
        assert method == 'GET'
        if path == '/github/connection':
            return {'connected': False}
        return {'/repository-connections': repos, '/analyses': analyses, '/incidents': [old_incident]}.get(path, [])
    monkeypatch.setattr('src.repair.dashboard_client.call_api', backend)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / 'dashboard/app.py')).run(timeout=15)
    assert not app.exception
    assert app.selectbox(key='active_repository').value == 'owner/spam_detector'
    assert app.selectbox(key='analysis-owner/spam_detector').value == 'spam-analysis'
    assert any('analysis results only' in e.value for e in app.info)
    assert not any('budget exhausted' in e.value for e in app.warning)
    assert not any(w.label == 'Investigation' for w in app.selectbox)
    app.selectbox(key='active_repository').set_value('pypa/sampleproject').run()
    assert not app.exception
    assert app.selectbox(key='analysis-pypa/sampleproject').value == 'old-analysis'
    assert all(w.value == 'old-incident' for w in app.selectbox if w.label == 'Investigation')
    assert any('budget exhausted' in e.value for e in app.warning)
    app.selectbox(key='active_repository').set_value('owner/spam_detector').run()
    assert not app.exception
    assert not any(w.label == 'Investigation' for w in app.selectbox)
