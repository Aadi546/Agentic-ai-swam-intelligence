import json

import httpx
import pytest

from src.repair.agents import ModelGateway
from src.repair.models import Package, RepositoryProfile
from src.repair.store import Store
from src.repair.team_models import HypothesisAssessment, ToolAction


def gateway(tmp_path, monkeypatch, response):
    monkeypatch.setenv('REPAIR_MODEL_PROVIDER', 'ollama')
    store = Store(tmp_path / 'db')
    item = store.enqueue('a/b', 'a' * 40, 'manual', 'test', {})
    profile = RepositoryProfile(full_name='a/b', installation_id=1, allowed_paths=['src'],
        packages=[Package(language='node', image='node', checks=[['npm', 'test']], test_paths=['tests'])])
    client = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={'message': {'content': json.dumps(response)}})))
    return ModelGateway(store, client), item, profile


def test_known_evidence_id_object_is_canonicalized_without_fabrication(tmp_path, monkeypatch):
    response = {'hypotheses': [
        {'id': 'H1', 'explanation': 'Cause', 'status': 'supported', 'supporting': [{'id': 'known'}]},
        {'id': 'H2', 'explanation': 'Alternative', 'status': 'rejected', 'contradicting': ['known']}],
        'next_action': 'ready', 'selected_hypothesis': 'H1', 'brief': 'Supported cause'}
    api, item, profile = gateway(tmp_path, monkeypatch, response)
    result = api.ask(item['id'], profile, 'hypothesis agent', {'evidence': [{'id': 'known', 'source': 'src/a.js:1'}]}, HypothesisAssessment)
    assert result.hypotheses[0].supporting == ['known']
    response['hypotheses'][0]['supporting'] = [{'id': 'invented'}]
    with pytest.raises(ValueError):
        api.ask(item['id'], profile, 'hypothesis agent', {'evidence': [{'id': 'known', 'source': 'src/a.js:1'}]}, HypothesisAssessment)


def test_tool_command_can_only_resolve_to_a_preapproved_check(tmp_path, monkeypatch):
    response = {'action': 'run_check', 'package_index': 0, 'checks': [['npm', 'test']], 'explanation': 'Verify behavior'}
    api, item, profile = gateway(tmp_path, monkeypatch, response)
    action = api.ask(item['id'], profile, 'retrieval agent', {}, ToolAction)
    assert action.check_index == 0
    response['checks'] = [['curl', 'https://untrusted.test']]
    with pytest.raises(ValueError):
        api.ask(item['id'], profile, 'retrieval agent', {}, ToolAction)


def test_invented_string_citations_are_retried_and_never_accepted(tmp_path, monkeypatch):
    response = {'hypotheses': [
        {'id': 'H1', 'explanation': 'Cause', 'status': 'supported', 'supporting': ['src/a.js:999']},
        {'id': 'H2', 'explanation': 'Alternative', 'supporting': []}],
        'next_action': 'evidence', 'selected_hypothesis': None, 'brief': 'Need exact evidence'}
    api, item, profile = gateway(tmp_path, monkeypatch, response)
    with pytest.raises(ValueError, match='invalid structured output twice'):
        api.ask(item['id'], profile, 'hypothesis agent', {'evidence': [{'id': 'known', 'source': 'src/a.js:1'}]}, HypothesisAssessment)
    errors = [e for e in api.store.events(item['id']) if e['kind'] == 'invalid_model_output']
    assert len(errors) == 2
    assert not any(e['kind'] == 'hypothesis agent' for e in api.store.events(item['id']))
