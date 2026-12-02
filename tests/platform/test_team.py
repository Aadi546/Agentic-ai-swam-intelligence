import json

import pytest

from src.repair.models import (
    ApprovalDecision,
    Diagnosis,
    Edit,
    Execution,
    Package,
    Repair,
    RepositoryProfile,
)
from src.repair.service import RepairService
from src.repair.team_models import (
    CandidateReview,
    Hypothesis,
    HypothesisAssessment,
    ToolAction,
)
from src.repair.team_models import TestPlan as AgentTestPlan

SHA = 'a' * 40


class Source:
    def __init__(self, installation):
        pass

    def snapshot(self, repo, sha, root):
        (root / 'src').mkdir(parents=True)
        (root / 'tests').mkdir()
        (root / 'src/app.py').write_text('def divide(x):\n    return 10 / x\n')
        (root / 'tests/test_original.py').write_text('from src.app import divide\ndef test_zero():\n    assert divide(0) == 0\n')

    def head(self, profile):
        return SHA

    def failure_logs(self, *args):
        return 'ZeroDivisionError'

    def publish(self, *args):
        return {'url': 'https://github.com/a/b/pull/1', 'number': 1}


class Runner:
    calls = 0
    def execute(self, root, package, command):
        self.calls += 1
        source = (root / 'src/app.py').read_text()
        fixed = 'if x else' in source or 'if x == 0' in source
        return Execution(command=command, code=0 if fixed else 1, output='passed' if fixed else 'ZeroDivisionError')


class Gateway:
    def __init__(self):
        self.calls = []
        self.b_attempts = 0

    def ask(self, identifier, profile, role, context, schema):
        self.calls.append((role, context))
        if schema is Diagnosis:
            return Diagnosis(classification='application', summary='Division by zero')
        if schema is HypothesisAssessment:
            ref = context['evidence'][0]['id']
            return HypothesisAssessment(hypotheses=[Hypothesis(id='H1', explanation='Missing zero guard', status='supported', supporting=[ref]),
                Hypothesis(id='H2', explanation='Dependency issue', status='rejected', contradicting=[ref])], next_action='ready', selected_hypothesis='H1', brief='Handle zero and preserve other division')
        if schema is ToolAction:
            return ToolAction(action='search_code', query='divide', explanation='Inspect operation')
        if schema is AgentTestPlan:
            return AgentTestPlan(challenge_edits=[Edit(path='tests/test_edges.py', after='from src.app import divide\ndef test_negative():\n    assert divide(-2) == -5\n')], explanation='Preserve division for negative values')
        if schema is Repair:
            assert 'challenge_edits' not in context
            assert 'def test_negative' not in json.dumps(context)
            if role.endswith('B'):
                self.b_attempts += 1
                after = 'return 10 / x' if self.b_attempts == 1 else 'return 0 if x == 0 else 10 / x'
            else:
                after = 'return 10 / x if x else 0'
            return Repair(edits=[Edit(path='src/app.py', before='return 10 / x', after=after)], explanation='Handle zero input')
        return CandidateReview(decision='accept', explanation='Behavior and regression evidence agree')


@pytest.fixture
def team_service(tmp_path):
    gateway = Gateway()
    service = RepairService(tmp_path / 'state', gateway=gateway, runner=Runner(), github_factory=Source)
    profile = RepositoryProfile(full_name='a/b', installation_id=1, enabled=True, publication_enabled=True, ci_spending_confirmed=True,
        allowed_paths=['src', 'tests'], packages=[Package(language='python', image='test', checks=[['python', '-m', 'pytest', 'tests']], test_paths=['tests'])])
    service.store.save_profile(profile)
    return service


def test_team_compares_independent_candidates_and_persists_approval(team_service):
    service = team_service
    item = service.store.enqueue('a/b', SHA, 'ci', 'one', {'run_id': 1})
    service.work_once()
    result = service.store.incident(item['id'])
    assert result['status'] == 'AWAITING_APPROVAL', result.get('reason')
    assert result['selection']['eligible'] == ['A', 'B']
    assert result['candidates']['B']['version'] == 2
    assert result['candidates']['A']['test_bundle_hash'] == result['candidates']['B']['test_bundle_hash']
    assert service.graph_for(result).get_state(service.config(item['id'])).next == ('approval',)
    assert any(e['kind'] == 'tool_observation' for e in service.store.events(item['id']))
    old_calls = len(service.gateway.calls)
    restored = RepairService(service.root, gateway=service.gateway, runner=service.runner, github_factory=Source)
    candidate = result['candidate']
    restored.decide(item['id'], ApprovalDecision(candidate_hash=candidate['hash'], base_sha=SHA, approved=True))
    restored.resume_decisions()
    assert restored.store.incident(item['id'])['status'] == 'PR_OPEN'
    assert len(service.gateway.calls) == old_calls
    assert restored.store.memories('a/b')


def test_only_approved_verified_outcomes_enter_memory(team_service):
    item = team_service.store.enqueue('a/b', SHA, 'manual', 'memory', {})
    with pytest.raises(ValueError):
        team_service.store.remember(item['id'])


def test_restart_after_tool_turn_does_not_repeat_completed_roles(team_service):
    service = team_service
    item = service.store.enqueue('a/b', SHA, 'ci', 'checkpoint', {'run_id': 1})
    graph = service.graph_for(item)
    graph.invoke({'id': item['id']}, service.config(item['id']), interrupt_after=['tool'])
    assert graph.get_state(service.config(item['id'])).next == ('hypothesis',)
    service.store.update(item['id'], status='QUEUED')
    service.work_once()
    roles = [r for r, context in service.gateway.calls]
    assert roles.count('triage') == 1
    assert roles.count('retrieval agent') == 1
    assert service.store.incident(item['id'])['status'] == 'AWAITING_APPROVAL'


def test_reviewer_blocks_candidates_that_pass_tests(team_service):
    original = team_service.gateway.ask
    def ask(identifier, profile, role, context, schema):
        if schema is CandidateReview:
            return CandidateReview(decision='revise', explanation='Patch violates a required behavior')
        return original(identifier, profile, role, context, schema)
    team_service.gateway.ask = ask
    item = team_service.store.enqueue('a/b', SHA, 'ci', 'rejected', {'run_id': 1})
    team_service.work_once()
    result = team_service.store.incident(item['id'])
    assert result['status'] == 'NEEDS_HUMAN'
    assert 'candidate' not in result
    assert all(c['version'] == 2 for c in result['candidates'].values())


def test_blocked_turn_resumes_without_replaying_completed_investigation(team_service):
    original = team_service.gateway.ask
    def fail_once(identifier, profile, role, context, schema):
        if role == 'test agent':
            raise RuntimeError('Temporary model outage')
        return original(identifier, profile, role, context, schema)
    team_service.gateway.ask = fail_once
    item = team_service.store.enqueue('a/b', SHA, 'ci', 'resume', {'run_id': 1})
    team_service.work_once()
    assert team_service.store.incident(item['id'])['status'] == 'BLOCKED'
    prior = [role for role, _ in team_service.gateway.calls].count('triage')
    team_service.gateway.ask = original
    team_service.resume_blocked(item['id'])
    team_service.work_once()
    assert team_service.store.incident(item['id'])['status'] == 'AWAITING_APPROVAL'
    assert [role for role, _ in team_service.gateway.calls].count('triage') == prior


def test_index_keeps_evidence_for_both_commit_versions(tmp_path):
    from src.repair.index import EvidenceIndex
    root = tmp_path / 'source'
    root.mkdir()
    file = root / 'app.py'
    file.write_text('old_identifier = 1')
    index = EvidenceIndex(tmp_path / 'index.db')
    index.build('a/b', 'a' * 40, root)
    file.write_text('new_identifier = 2')
    index.build('a/b', 'b' * 40, root)
    assert 'old_identifier' in index.search('a/b', 'a' * 40, ['old_identifier'])[0]['content']
    assert 'new_identifier' in index.search('a/b', 'b' * 40, ['new_identifier'])[0]['content']


def test_runtime_grouping_duplicate_delivery_and_commit_binding(team_service):
    from src.repair.team_models import RuntimeEvent
    store = team_service.store
    store.save_deployment({'id': 'deployment', 'repo': 'a/b', 'commit': SHA, 'active': True})
    event = RuntimeEvent(event_id='one', deployment_id='deployment', commit=SHA, error_type='TypeError', message='error', timestamp='2026-11-19T00:00:00Z')
    one = store.runtime_incident(event)
    duplicate = store.runtime_incident(event)
    repeated = store.runtime_incident(event.model_copy(update={'event_id': 'two'}))
    assert one['id'] == duplicate['id'] == repeated['id']
    assert repeated['occurrences'] == 2
    with pytest.raises(ValueError):
        store.runtime_incident(event.model_copy(update={'commit': 'b' * 40}))
    assert store.incident(one['id'])['workflow_version'] == 2


def test_tool_rejects_path_escape_and_unapproved_command(team_service):
    from src.repair.team_tools import TeamTools
    source = team_service.artifact_dir('a' * 32) / 'source'
    source.mkdir()
    tools = TeamTools(team_service, team_service.store.profile('a/b'), source, SHA)
    assert tools.execute(ToolAction(action='read_source', path='../.env', explanation='bad')).error
    assert tools.execute(ToolAction(action='run_check', package_index=999, explanation='bad')).error


def test_identical_proposals_are_reported_as_convergence(team_service):
    original = team_service.gateway.ask
    def ask(identifier, profile, role, context, schema):
        if schema is Repair:
            return Repair(edits=[Edit(path='src/app.py', before='return 10 / x', after='return 10 / x if x else 0')], explanation='Same justified repair')
        return original(identifier, profile, role, context, schema)
    team_service.gateway.ask = ask
    item = team_service.store.enqueue('a/b', SHA, 'ci', 'converged', {'run_id': 1})
    team_service.work_once()
    result = team_service.store.incident(item['id'])
    assert result['status'] == 'AWAITING_APPROVAL', result.get('reason')
    assert result['candidates']['B']['version'] == 2
    assert result['selection']['distinct_repairs'] == 1
    assert result['selection']['converged'] is True
