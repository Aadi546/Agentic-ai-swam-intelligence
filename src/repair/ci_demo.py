"""Local educational CI: actual Git commits, sandbox checks and optional agents.

All writes stay inside owned session directories. There are no GitHub calls.
"""
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from .models import ApprovalDecision, Package, RepositoryProfile
from .queue_lifecycle import ACTIVE, WorkCancelled
from .runtime import redact
from .store import worker_lock


class CIDemo:
    namespace = 'ci'
    template_name = 'python-service'
    incident_summary = 'Guest checkout crashes after Developer B simplified tax handling.'
    expected_behavior = 'Guest checkout without a tax rate returns the subtotal; explicit tax, zero orders, negative-input validation and shipping behaviour must remain correct.'

    def __init__(self, service):
        self.service, self.store = service, service.store
        self.root = service.root / (self.namespace + '-demo')
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, identifier):
        if len(identifier) != 32 or any(c not in '0123456789abcdef' for c in identifier):
            raise ValueError('Invalid CI demo session')
        return self.root / identifier

    def state(self, identifier):
        self.path(identifier)
        body = self.store.get(self.namespace + ':session:' + identifier)
        if not body:
            raise KeyError(identifier)
        return body

    def save(self, body):
        self.store.put(self.namespace + ':session:' + body['id'], body)

    def current(self):
        identifier = self.store.get(self.namespace + ':current')
        return self.view(identifier) if identifier else None

    def view(self, identifier):
        body = dict(self.state(identifier))
        if body.get('job_id'):
            body['job'] = self.store.job(body['job_id'])
        if body.get('incident_id'):
            body['incident'] = self.store.incident(body['incident_id'])
            body['agent_events'] = self.store.events(body['incident_id'])
        body['events'] = self.store.events(identifier)
        return body

    def create(self, *, reset=False):
        with worker_lock(self.root / 'sessions.lock'):
            current = self.store.get(self.namespace + ':current')
            if current and not reset:
                return self.view(current)
            if current:
                body = self.state(current)
                body['retired'] = True
                self.save(body)
                if body.get('job_id') and self.store.job(body['job_id'])['status'] in ACTIVE:
                    self.store.cancel_job(body['job_id'])
                if body.get('incident_id'):
                    incident = self.store.incident(body['incident_id'])
                    if incident['status'] in ACTIVE | {'AWAITING_APPROVAL'}:
                        if incident['status'] == 'AWAITING_APPROVAL':
                            self.store.archive_record('incidents', incident['id'], True)
                        else:
                            self._cancel_incident(incident)
            identifier = uuid.uuid4().hex
            self.path(identifier).mkdir()
            body = {'id': identifier, 'status': 'PREPARING', 'contributions': {}, 'main_sha': None,
                    'retired': False, 'mode': 'local_demonstration'}
            self.save(body)
            self.store.put(self.namespace + ':current', identifier)
            self._queue(body, 'initialize')
            return self.view(identifier)

    def _cancel_incident(self, incident):
        # Same durable cancellation semantics as the existing queue controls.
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            current = self.store.incident(incident['id'])
            self.store._cancel_record(db, 'incidents', current)

    def active(self, identifier):
        body = self.state(identifier)
        if body.get('retired') or self.store.get(self.namespace + ':current') != identifier:
            raise WorkCancelled('This demo session was reset; start with the current session')
        return body

    def _queue(self, body, operation):
        job = self.store.create_job('ci_demo', {'ci_session_id': body['id'], 'operation': operation, 'scenario': self.namespace})
        body['job_id'] = job['id']
        self.save(body)
        return job

    def action(self, identifier, operation, decision=None, provider='ollama', cloud_allowed=False):
        self.state(identifier)
        with worker_lock(self.path(identifier) / 'action.lock'):
            body = self.active(identifier)
            if body.get('job_id') and self.store.job(body['job_id'])['status'] in ACTIVE:
                return self.view(identifier)
            if operation not in {'initialize', 'submit_A', 'merge_A', 'submit_B', 'check_B', 'investigate', 'apply', 'merge_B'}:
                raise ValueError('Unknown demo action')
            if body.get('incident_id') and self.store.incident(body['incident_id'])['status'] in ACTIVE:
                raise ValueError('Wait for the current agent investigation')
            if operation == 'investigate':
                if provider not in ('ollama', 'groq', 'gemini') or (provider != 'ollama' and not cloud_allowed):
                    raise ValueError('External model processing requires explicit permission')
                body.update(model_provider=provider, cloud_allowed=cloud_allowed)
            if operation == 'apply':
                incident = self.store.incident(body.get('incident_id', ''))
                if incident['status'] == 'AWAITING_APPROVAL':
                    if not decision:
                        raise ValueError('Approve the exact candidate before applying it')
                    approved = ApprovalDecision.model_validate(decision)
                    if not approved.approved:
                        raise ValueError('An affirmative approval is required')
                    if body.get('approval_main') != body['main_sha']:
                        raise ValueError('Main changed; new verification and approval required')
                    self.service.decide(incident['id'], approved)
                elif incident['status'] != 'PATCH_READY':
                    raise ValueError('No approved local repair is ready')
            self._queue(body, operation)
            return self.view(identifier)

    @staticmethod
    def git(root, *args):
        result = subprocess.run(['git', '-C', str(root), '-c', 'user.name=Local CI Demo',
                                 '-c', 'user.email=ci-demo@localhost', *args], capture_output=True,
                                text=True, encoding='utf-8', errors='replace', timeout=30, check=False)
        if result.returncode:
            raise ValueError('Local Git: ' + redact(result.stderr[-1500:]))
        return result.stdout.strip()

    def repository(self, body):
        return self.path(body['id']) / 'repository'

    def commit(self, root, message):
        self.git(root, 'add', 'src', 'tests', 'README.md')
        self.git(root, 'commit', '-m', message)
        return self.git(root, 'rev-parse', 'HEAD')

    def suite_hash(self, root, sha):
        return self.git(root, 'rev-parse', sha + ':tests')

    def check(self, body, branch):
        root = self.repository(body)
        sha = self.git(root, 'rev-parse', branch)
        main = self.git(root, 'rev-parse', 'main')
        package = Package(language='python', image=body['image'], checks=[['python', '-m', 'pytest', 'tests', '-q']], test_paths=['tests'], framework='pytest')
        profile = RepositoryProfile(source='local', full_name='ci/session-' + body['id'], local_root=str(root),
                                    enabled=True, packages=[package], allowed_paths=['src', 'tests'])
        with tempfile.TemporaryDirectory(prefix='check-', dir=self.path(body['id'])) as directory:
            snapshot = Path(directory) / 'source'
            self.service.source_for(profile).snapshot(profile.full_name, sha, snapshot)
            result = self.service.runner.execute(snapshot, package, package.checks[0]).model_dump()
        result.update(sha=sha, main_sha=main, test_hash=self.suite_hash(root, sha), passed=result['code'] == 0)
        self.store.event(body['id'], 'ci_check_completed', {'branch': branch, **result})
        return result

    def _initialize(self, body):
        root = self.repository(body)
        if not (root / '.git').exists():
            template = Path(__file__).resolve().parents[2] / 'demos' / self.template_name
            shutil.copytree(template, root, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__', '.pytest_cache'))
            self.git(root, 'init', '-b', 'main')
        if not body.get('main_sha'):
            # A resumed initialization may already have created its first commit.
            try:
                body['main_sha'] = self.git(root, 'rev-parse', 'main')
            except ValueError:
                body['main_sha'] = self.commit(root, 'Healthy ' + self.template_name + ': local educational baseline')
        if not body.get('image'):
            from .environments import EnvironmentBuilder
            body['image'] = EnvironmentBuilder(self.service).base('python')
        self.save(body)
        body['baseline'] = self.check(body, 'main')
        body['status'] = 'READY' if body['baseline']['passed'] else 'BLOCKED'

    def _submit(self, body, author):
        if author in body['contributions']:
            if body['contributions'][author]['status'] == 'CHECKING':
                self._check_contribution(body, author)
            return
        if not body.get('baseline', {}).get('passed'):
            raise ValueError('The baseline must pass first')
        if author == 'B' and body['contributions'].get('A', {}).get('status') != 'MERGED':
            raise ValueError('Merge Developer A first')
        root, branch = self.repository(body), 'developer-' + author.lower()
        self.git(root, 'checkout', '-B', branch, 'main')
        title = self._write_contribution(root, author)
        sha = self.commit(root, title)
        body['contributions'][author] = {'branch': branch, 'title': title, 'sha': sha, 'status': 'CHECKING',
                                         'diff': self.git(root, 'diff', 'main', branch, '--', 'src', 'tests')}
        self.save(body)
        self._check_contribution(body, author)

    def _write_contribution(self, root, author):
        if author == 'A':
            (root / 'src/shipping.py').write_text('def shipping_cost(subtotal):\n    """Orders of 50 or more qualify for free shipping."""\n    if subtotal < 0:\n        raise ValueError("subtotal must be nonnegative")\n    return 0 if subtotal >= 50 else 5\n', encoding='utf-8')
            (root / 'tests/test_shipping.py').write_text('import pytest\nfrom src.shipping import shipping_cost\n\ndef test_shipping_threshold():\n    assert shipping_cost(49) == 5\n    assert shipping_cost(50) == 0\n\ndef test_invalid_shipping_subtotal():\n    with pytest.raises(ValueError):\n        shipping_cost(-1)\n', encoding='utf-8')
            title = 'Add free shipping for orders of 50 or more'
        else:
            source = root / 'src/service.py'
            original = source.read_text(encoding='utf-8')
            expected = '    rate = 0 if tax_rate is None else tax_rate'
            if original.count(expected) != 1:
                raise ValueError('The trusted demo template changed')
            source.write_text(original.replace(expected, '    rate = tax_rate'), encoding='utf-8')
            title = 'Simplify tax handling (prepared educational defect)'
        return title

    def _check_contribution(self, body, author):
        item = body['contributions'][author]
        item['check'] = self.check(body, item['branch'])
        item['sha'] = item['check']['sha']
        item['status'] = 'PASSED' if item['check']['passed'] else 'FAILED'

    def _merge(self, body, author):
        item = body['contributions'].get(author, {})
        if item.get('status') == 'MERGED':
            return
        result, root = item.get('check', {}), self.repository(body)
        if self.git(root, 'status', '--porcelain', '--untracked-files=no'):
            raise ValueError('Commit tracked changes before merging')
        if result.get('passed') and result.get('sha') == self.git(root, 'rev-parse', 'main') == self.git(root, 'rev-parse', item['branch']):
            # Recover a crash after Git fast-forwarded but before session persistence.
            body['main_sha'], item['status'] = result['sha'], 'MERGED'
            if author == 'B':
                body['status'] = 'COMPLETED'
            return
        if not result.get('passed') or result.get('sha') != self.git(root, 'rev-parse', item.get('branch', 'main')) or result.get('main_sha') != self.git(root, 'rev-parse', 'main'):
            raise ValueError('Merge blocked: passing checks for the current source and main are required')
        if result['test_hash'] != self.suite_hash(root, item['branch']):
            raise ValueError('The authoritative test suite changed')
        self.git(root, 'checkout', 'main')
        self.git(root, 'merge', '--ff-only', item['branch'])
        body['main_sha'] = self.git(root, 'rev-parse', 'main')
        item['status'] = 'MERGED'
        if author == 'B':
            body['status'] = 'COMPLETED'
        self.store.event(body['id'], 'contribution_merged', {'author': author, 'sha': body['main_sha']})

    def _investigate(self, body):
        if body.get('incident_id'):
            existing = self.store.incident(body['incident_id'])
            if existing['status'] not in ('NEEDS_HUMAN', 'BLOCKED', 'STALE', 'CANCELLED'):
                return
        item = body['contributions'].get('B', {})
        if item.get('status') != 'FAILED':
            raise ValueError('Run Developer B tests and establish a failure first')
        self._check_contribution(body, 'B')
        if item['check']['passed'] or item['check']['code'] != 1 or 'FAILED' not in item['check']['output']:
            raise ValueError('An executable test failure is required; environment errors are not defects')
        root = self.repository(body)
        frozen = self.path(body['id']) / 'repair-source'
        if not frozen.exists():
            self.git(self.path(body['id']), 'clone', '--no-hardlinks', '--branch', item['branch'], str(root), str(frozen))
        profile = RepositoryProfile(source='local', full_name='ci/session-' + body['id'], local_root=str(frozen),
            branch=item['branch'], snapshot_sha=item['sha'], policy_version=3, enabled=True,
            allowed_paths=['src', 'tests'], model_provider=body.get('model_provider', 'ollama'), cloud_allowed=body.get('cloud_allowed', False),
            packages=[Package(language='python', image=body['image'], checks=[['python', '-m', 'pytest', 'tests', '-q']], test_paths=['tests'], framework='pytest')])
        self.store.save_profile(profile)
        attempt = body.get('investigation_attempt', 0) + 1
        incident = self.store.enqueue(profile.full_name, item['sha'], 'ci_demo', 'ci:' + body['id'] + ':' + item['sha'] + ':' + str(attempt),
            {'summary': self.incident_summary,
             'expected_behavior': self.expected_behavior,
             'logs': item['check']['output'], 'ci_session_id': body['id'], 'baseline': item['check']}, workflow_version=3)
        self.store.update(incident['id'], profile_snapshot=profile.model_dump(), model_call_limit=64, ci_session_id=body['id'])
        body.update(incident_id=incident['id'], investigation_attempt=attempt, approval_main=body['main_sha'])

    def _apply(self, body):
        incident = self.store.incident(body['incident_id'])
        item, root = body['contributions']['B'], self.repository(body)
        candidate = incident.get('candidate', {})
        decision = self.store.get('decision:' + incident['id'], {})
        if incident['status'] != 'PATCH_READY' or not decision.get('approved') or decision.get('candidate_hash') != candidate.get('hash') or decision.get('base_sha') != candidate.get('base_sha'):
            raise ValueError('Exact approved and verified local repair required')
        published = incident['publication']
        if item.get('applied_hash') == candidate['hash'] or (
            self.git(root, 'rev-parse', item['branch']) == published['sha']
            and self.git(root, 'rev-parse', 'main') == body['approval_main']
        ):
            item['applied_hash'] = candidate['hash']
            self._check_contribution(body, 'B')
            return
        if self.git(root, 'rev-parse', item['branch']) != candidate['base_sha'] or self.git(root, 'rev-parse', 'main') != body['approval_main']:
            raise ValueError('Source or main changed; revalidation and new approval required')
        frozen = self.path(body['id']) / 'repair-source'
        # Fetch only from our owned local repair repository; never from GitHub.
        self.git(root, 'fetch', str(frozen), published['branch'])
        repaired = self.git(root, 'rev-parse', 'FETCH_HEAD')
        if repaired != published['sha'] or self.suite_hash(root, repaired) == '':
            raise ValueError('Published repair changed')
        # Existing trusted tests must remain byte-for-byte identical.
        for path in self.git(root, 'ls-tree', '-r', '--name-only', candidate['base_sha'], 'tests').splitlines():
            if self.git(root, 'rev-parse', repaired + ':' + path) != self.git(root, 'rev-parse', candidate['base_sha'] + ':' + path):
                raise ValueError('A repair cannot change authoritative tests')
        self.git(root, 'checkout', item['branch'])
        self.git(root, 'merge', '--ff-only', repaired)
        item['applied_hash'] = candidate['hash']
        self.save(body)
        self._check_contribution(body, 'B')
        item['diff'] = self.git(root, 'diff', 'main', item['branch'], '--', 'src', 'tests')

    def run_job(self, job):
        identifier = job['ci_session_id']
        with worker_lock(self.path(identifier) / 'action.lock'):
            body = self.active(identifier)
            self.store.check_active(job['id'])
            operation = job['operation']
            self.store.update_job(job['id'], stage=operation)
            self.store.event(identifier, 'ci_action_started', {'action': operation})
            if operation == 'initialize':
                self._initialize(body)
            elif operation.startswith('submit_'):
                self._submit(body, operation[-1])
            elif operation.startswith('merge_'):
                self._merge(body, operation[-1])
            elif operation == 'check_B':
                self._check_contribution(body, 'B')
            elif operation == 'investigate':
                self._investigate(body)
            elif operation == 'apply':
                self._apply(body)
            self.active(identifier)
            self.store.check_active(job['id'])
            self.save(body)
            self.store.update_job(job['id'], status='COMPLETED', stage='completed')
            self.store.event(identifier, 'ci_action_completed', {'action': operation})
