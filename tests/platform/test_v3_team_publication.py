import json
from pathlib import Path

import httpx
import pytest

from src.repair.models import (
    Diagnosis,
    Edit,
    Execution,
    Package,
    Repair,
    RepositoryProfile,
    digest,
)
from src.repair.public_github import PublicGitHub
from src.repair.service import RepairService
from src.repair.team_models import (
    CandidateReview,
    Hypothesis,
    HypothesisAssessment,
    HypothesisVerdict,
    ToolAction,
)
from src.repair.team_models import TestPlan as FrozenTestPlan

SHA = 'a' * 40


class Source:
    def snapshot(self, repo, sha, root):
        (root / 'src').mkdir(parents=True)
        (root / 'tests').mkdir()
        (root / 'src/app.py').write_text('def divide(x):\n    return 10 / x\n')

    def head(self, profile):
        return SHA


class Runner:
    def execute(self, root, package, command):
        fixed = 'if x' in (Path(root) / 'src/app.py').read_text()
        return Execution(command=command, code=0 if fixed else 8, output='passed' if fixed else 'ZeroDivisionError: division by zero')


class Gateway:
    def __init__(self):
        self.rounds = 0

    def ask(self, identifier, profile, role, context, schema):
        if schema is Diagnosis:
            return Diagnosis(classification='application', summary='Division failure')
        if schema is HypothesisAssessment:
            self.rounds += 1
            ref = context['evidence'][0]['id']
            return HypothesisAssessment(hypotheses=[Hypothesis(id='H1', explanation='Zero guard missing', supporting=[ref], status='supported'),
                Hypothesis(id='H2', explanation='Dependency failure', contradicting=[ref], status='rejected')], next_action='ready' if self.rounds >= 5 else 'evidence', selected_hypothesis='H1', brief='Return zero on zero input, preserve normal division')
        if schema is ToolAction:
            return ToolAction(action='read_source', path='src/app.py', explanation='Inspect guard')
        if schema is HypothesisVerdict:
            self.rounds += 1
            return HypothesisVerdict(selected_hypothesis='H1', next_action='test' if self.rounds >= 5 else 'retrieve',
                cause='Missing zero guard in the observed division', supporting=[context['evidence'][0]['source']], contradicting=[],
                contradicted_hypotheses=[], reason='Current source explains the reported zero-input failure')
        if schema is FrozenTestPlan:
            assert context['profile']['packages'][0]['framework'] == 'pytest'
            return FrozenTestPlan(challenge_edits=[Edit(path=context['new_test_paths'][0], after='from src.app import divide\ndef test_normal(): assert divide(2) == 5\n')], explanation='Preserve normal division')
        if issubclass(schema, Repair):
            assert 'challenge_edits' not in context
            assert 'def test_normal' not in json.dumps(context)
            after = 'return 10 / x if x else 0' if role.endswith('A') else 'return 0 if x == 0 else 10 / x'
            return Repair(edits=[Edit(path='src/app.py', before='return 10 / x', after=after)], explanation='Handle zero input')
        return CandidateReview(decision='accept', findings=[], explanation='Correct guarded behavior')


def test_v3_six_round_budget_native_failure_codes_and_frozen_independent_tests(tmp_path):
    gateway = Gateway()
    service = RepairService(tmp_path, gateway=gateway, runner=Runner())
    source = Source()
    service.source_for = lambda _: source
    profile = RepositoryProfile(source='github_public', full_name='a/b', enabled=True, policy_version=3, snapshot_sha=SHA, allowed_paths=['.'],
        packages=[Package(language='python', framework='pytest', image='immutable-image', checks=[['python', '-m', 'pytest']], test_paths=['tests'])])
    service.store.save_profile(profile)
    item = service.store.enqueue('a/b', SHA, 'discovery', 'case', {'summary': 'Zero input should return zero'})
    assert item['workflow_version'] == 3
    service.work_once()
    result = service.store.incident(item['id'])
    assert result['status'] == 'AWAITING_APPROVAL', result.get('reason')
    assert gateway.rounds == 5
    assert result['candidate']['verification']['before']['code'] == 8
    assert result['candidates']['A']['test_bundle_hash'] == result['candidates']['B']['test_bundle_hash']
    assert result['selection']['distinct_repairs'] == 2
    assert all(c['eligible'] for c in result['candidates'].values())
    assert service.store.events(item['id'])


def candidate():
    body = {'base_sha': SHA, 'files': {'src/cli.js': 'fixed'}, 'summary': 'Fix crash', 'verification': {'checks': [{'code': 0}]}, 'review': {'explanation': 'Accepted'}}
    body['hash'] = digest(json.dumps(body, sort_keys=True))
    return body


def test_fork_publication_preserves_modes_is_idempotent_and_protects_human_changes():
    writes, state = [], {'branch': False, 'pr': False, 'changed': False}
    source = PublicGitHub('upstream/repo', SHA, authenticated=False)
    source.head = lambda _: SHA
    def request(method, path, **kwargs):
        if method != 'GET':
            writes.append((path, kwargs))
        if path == '/user': value = {'login': 'me'}
        elif path == '/repos/me/repo': value = {'parent': {'full_name': 'upstream/repo'}}
        elif path.endswith('/git/commits/' + SHA): value = {'tree': {'sha': 'base'}}
        elif path.endswith('/git/trees/base'): value = {'tree': [{'path': 'src/cli.js', 'mode': '100755', 'type': 'blob'}]}
        elif path.endswith('/git/blobs'): value = {'sha': 'blob'}
        elif path.endswith('/git/trees'):
            assert kwargs['json']['tree'][0]['mode'] == '100755'
            value = {'sha': 'tree'}
        elif '/git/matching-refs/' in path: value = [{'ref': 'refs/heads/agent/fix/id', 'object': {'sha': 'fixed'}}] if state['branch'] else []
        elif path.endswith('/git/commits/fixed'): value = {'tree': {'sha': 'human' if state['changed'] else 'tree'}, 'parents': [{'sha': SHA}]}
        elif path.endswith('/git/commits'): value = {'sha': 'fixed'}
        elif path.endswith('/git/refs'):
            state['branch'] = True
            value = {}
        elif path.endswith('/pulls'):
            pr = {'number': 7, 'html_url': 'https://github.com/upstream/repo/pull/7', 'body': '<!-- repair-incident:id -->'}
            if method == 'POST':
                state['pr'] = True
                assert kwargs['json']['draft'] is True
                assert kwargs['json']['head'] == 'me:agent/fix/id'
                value = pr
            else:
                value = [pr] if state['pr'] else []
        else: raise AssertionError(path)
        return httpx.Response(200, json=value)
    source.request = request
    profile = RepositoryProfile(source='github_public', full_name='upstream/repo', branch='main', allowed_paths=['src'],
        packages=[Package(language='node', image='image', checks=[['npm', 'test']], test_paths=['tests'])])
    first = source.publish(profile, {'id': 'id'}, candidate())
    assert source.publish(profile, {'id': 'id'}, candidate()) == first
    assert sum(path.endswith('/pulls') for path, _ in writes) == 1
    assert sum(path.endswith('/git/refs') for path, _ in writes) == 1
    state['changed'] = True
    with pytest.raises(ValueError, match='human changes'):
        source.publish(profile, {'id': 'id'}, candidate())


def test_publication_requires_same_hash_and_explicit_approval(tmp_path):
    service = RepairService(tmp_path)
    profile = RepositoryProfile(source='github_public', full_name='upstream/repo', enabled=True, policy_version=3, allowed_paths=['src'],
        packages=[Package(language='node', image='image', checks=[['npm', 'test']], test_paths=['tests'])])
    service.store.save_profile(profile)
    incident = service.store.enqueue(profile.full_name, SHA, 'discovery', 'id', {})
    service.store.put('decision:' + incident['id'], {'approved': True, 'candidate_hash': 'different', 'base_sha': SHA})
    with pytest.raises(ValueError, match='Exact-candidate'):
        service.publish({'id': incident['id'], 'candidate': candidate()})
