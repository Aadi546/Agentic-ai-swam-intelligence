"""Durable GitHub import, real baseline discovery and quota-aware change watching."""
import json
import os
import shutil
import time
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

from .adapters import (
    classify_execution,
    detect_projects,
    failure_excerpt,
    package_from_plan,
)
from .analysis_models import DiscoveryAssessment, DiscoveryQueries
from .environments import EnvironmentBuilder
from .models import RepositoryProfile, digest
from .public_github import PublicGitHub, repository_name
from .queue_lifecycle import WorkCancelled
from .runtime import redact


class RepositoryAnalyser:
    def __init__(self, service, source_factory=PublicGitHub, builder=None):
        self.service, self.store = service, service.store
        self.source_factory = source_factory
        self.builder = builder or EnvironmentBuilder(service)

    def queue_import(self, request):
        name = repository_name(request.url)
        if request.ref and (request.ref.startswith('-') or any(c in request.ref for c in '\r\n\x00')):
            raise ValueError('Invalid Git reference')
        if request.model_provider in ('groq', 'gemini'):
            prefix = request.model_provider.upper()
            if not request.cloud_allowed:
                raise ValueError('Explicit repository cloud-inference permission is required')
            if not os.getenv(prefix + '_API_KEY') or not os.getenv(prefix + '_MODEL') or os.getenv('REPAIR_FREE_TIER_CONFIRMED') != 'true':
                raise ValueError('Configure the selected free-tier provider server-side first')
        job = self.store.create_job('import', {'url': name, 'ref': request.ref, 'watch': request.watch,
            'model_provider': request.model_provider, 'cloud_allowed': request.cloud_allowed, 'workflow_version': 3, 'model_calls': 0})
        self.store.event(job['id'], 'import_queued', {'repository': name, 'ref': request.ref})
        return job

    def queue_analysis(self, request, dedup=None, parent_job_id=None):
        connection = self.store.connection(request.repository_id)
        body = request.model_dump() | {'repository_id': connection['id'], 'workflow_version': 3, 'model_calls': 0, 'incidents': [], 'stage': 'queued'}
        if parent_job_id:
            body['parent_job_id'] = parent_job_id
        return self.store.create_job('analysis', body, dedup)

    def watch(self, identifier, enabled):
        connection = self.store.connection(identifier)
        if enabled and connection.get('archived'):
            raise ValueError('Restore the repository before watching it')
        active = [r for r in self.store.connections() if r.get('watch') and r['id'] != connection['id']]
        if enabled and len(active) >= int(os.getenv('REPAIR_WATCH_LIMIT', '3')):
            raise ValueError('Active watch limit reached; turn off another watch or configure REPAIR_WATCH_LIMIT')
        connection['watch'] = enabled
        if enabled:
            connection.setdefault('last_watched_sha', connection['sha'])
            connection.setdefault('watch_since', datetime.fromtimestamp(time.time() - 86400, UTC).isoformat())
        return self.store.save_connection(connection)

    def work_once(self):
        job = self.store.claim_job()
        if not job:
            return False
        started = time.monotonic()
        try:
            if job['kind'] == 'import':
                self.import_repository(job)
            elif job['kind'] == 'ci_demo':
                from .ci_demo import CIDemo
                from .calculator_demo import CalculatorDemo
                demo_type = CalculatorDemo if job.get('scenario') == 'calculator' else CIDemo
                demo_type(self.service).run_job(job)
            else:
                self.analyse(job)
        except WorkCancelled:
            self.store.update_job(job['id'], status='CANCELLED', stage='cancelled')
            self.store.event(job['id'], 'job_cancelled', {})
        except Exception as exc:  # noqa: BLE001 -- durable worker boundary, report without fabricated results
            if self.store.job(job['id']).get('cancel_requested'):
                self.store.update_job(job['id'], status='CANCELLED', stage='cancelled')
                return True
            self.store.update_job(job['id'], status='BLOCKED', error=redact(str(exc)))
            self.store.event(job['id'], 'job_blocked', {'error': redact(str(exc))})
        finally:
            self.store.update_job(job['id'], elapsed_seconds=round(time.monotonic() - started, 3))
        return True

    def import_repository(self, job):
        self.store.update_job(job['id'], stage='resolve')
        source = self.source_factory()
        resolved = source.resolve(job['url'], job.get('ref'))
        self.store.check_active(job['id'])
        try:
            connection = self.store.connection(resolved['full_name'])
        except KeyError:
            connection = {'id': uuid.uuid4().hex, 'watch': False, 'source': 'github_public'}
        connection.update(resolved)
        if job.get('model_provider') is not None:
            connection.update(model_provider=job['model_provider'], cloud_allowed=job.get('cloud_allowed', False))
        connection['import_job'] = job['id']
        self.store.save_connection(connection)
        if job.get('watch'):
            self.watch(connection['id'], True)
        from .analysis_models import AnalysisRequest
        analysis = self.queue_analysis(AnalysisRequest(repository_id=connection['id'], ref=resolved['sha']),
                                       dedup='initial:' + job['id'], parent_job_id=job['id'])
        self.store.update_job(job['id'], status='COMPLETED', stage='imported', repository_id=connection['id'], metadata=resolved, analysis_id=analysis['id'])
        self.store.event(job['id'], 'import_completed', {'repository_id': connection['id'], 'sha': resolved['sha'], 'analysis_id': analysis['id']})

    def cached_task(self, job, policy, role, context, schema):
        self.store.check_active(job['id'])
        key = 'analysis-task:' + job['id'] + ':' + digest(json.dumps([role, context], sort_keys=True))
        saved = self.store.get(key)
        if saved:
            return schema.model_validate(saved)
        self.store.event(job['id'], 'agent_started', {'role': role, 'task': key})
        try:
            result = self.service.gateway.ask(job['id'], policy, role, context, schema)
        except Exception as exc:
            self.store.event(job['id'], 'agent_blocked', {'role': role, 'task': key, 'error': redact(str(exc))})
            raise
        self.store.put(key, result.model_dump())
        self.store.event(job['id'], 'agent_completed', {'role': role, 'task': key})
        return result

    def analyse(self, job):
        connection = self.store.connection(job['repository_id'])
        source = self.source_factory()
        requested = job.get('ref')
        early_run = None
        if job.get('workflow_run_id') and not requested:
            early_run = source.request('GET', f'/repos/{connection["full_name"]}/actions/runs/{job["workflow_run_id"]}').json()
            requested = early_run['head_sha']
        if requested == connection['sha']:
            resolved = connection
            source.repository, source.sha, source.cutoff = connection['full_name'], connection['sha'], connection.get('history_cutoff', connection['commit_time'])
        else:
            resolved = source.resolve(connection['full_name'], requested or connection['branch'])
        sha, repo = resolved['sha'], connection['full_name']
        self.store.update_job(job['id'], stage='snapshot', sha=sha, full_name=repo, historical=resolved.get('historical', sha != connection['sha']))
        root = self.service.root / 'analyses' / job['id'] / 'source'
        if not root.is_dir():
            root.mkdir(parents=True)
            try:
                source.snapshot(repo, sha, root)
                (root.parent / 'snapshot.complete').write_text(sha)
            except Exception:
                shutil.rmtree(root)  # Fixed job-owned path, never a user checkout.
                raise
        elif not (root.parent / 'snapshot.complete').exists():
            shutil.rmtree(root)
            return self.analyse(job)
        plans = detect_projects(root)
        self.store.update_job(job['id'], stage='indexing', plans=plans)
        coverage = self.service.index.build(repo, sha, root, check_cancel=lambda: self.store.check_active(job['id']))
        self.store.check_active(job['id'])
        snapshot_info = root.parent / 'snapshot.coverage.json'
        if snapshot_info.exists():
            coverage['snapshot'] = json.loads(snapshot_info.read_text(encoding='utf-8'))
        self.store.event(job['id'], 'index_completed', coverage)
        self.store.update_job(job['id'], coverage=coverage)
        cutoff = resolved.get('history_cutoff', resolved['commit_time'])
        history_key = 'history:' + repo + ':' + sha + ':' + (cutoff if resolved.get('historical') else cutoff[:13])
        history = self.store.get(history_key)
        if history is None:
            records = source.historical_records(resolved.get('history_cutoff', resolved['commit_time']))
            history = {'records': records, 'coverage': source.coverage}
            self.store.put(history_key, history)
        self.store.check_active(job['id'])
        self.service.index.add_records(repo, sha, history['records'])
        self.store.update_job(job['id'], history_coverage=history['coverage'], history_cache_key=history_key, stage='environment preparation')
        if coverage.get('snapshot', {}).get('partial'):
            for plan in plans:
                plan.update(status='ANALYSIS_ONLY', error='Partial source snapshot: automatic execution and verified repair are disabled')
        else:
            plans = self.builder.prepare(root, plans, sha, job['id'])
        self.store.check_active(job['id'])
        ready = [p for p in plans if p.get('status') == 'READY']
        packages = [package_from_plan(p) for p in ready]
        connection.update(plans=plans, coverage=coverage, history_coverage=history['coverage'], last_analysis_id=job['id'])
        if not job.get('ref') or job['ref'] == connection['branch'] or sha == connection['sha']:
            connection.update({k: resolved[k] for k in ('sha', 'commit_time', 'history_cutoff', 'historical', 'reference') if k in resolved})
        self.store.save_connection(connection)
        self.store.update_job(job['id'], plans=plans, stage='baseline checks')
        baseline, findings = [], []
        for package in packages:
            for command in package.checks:
                cache = 'baseline:' + digest(json.dumps([sha, package.model_dump(), command], sort_keys=True))
                result = self.store.get(cache)
                if result is None:
                    result = self.service.runner.execute(root, package, command).model_dump()
                    self.store.put(cache, result)
                category = classify_execution(result, package)
                record = {'package': package.path, 'language': package.language, 'image_digest': package.image, 'classification': category, **result}
                baseline.append(record)
                self.store.event(job['id'], 'baseline_check', record)
                if category == 'defect':
                    findings.append({'summary': 'Reproducible ' + package.language + ' check failure in ' + package.path,
                                     'expected_behavior': 'The repository check must pass without the observed application failure.',
                                     'explanation': 'Observed failure in an actual baseline check; the team must distinguish root cause and flakiness.',
                                     'evidence_refs': ['baseline:' + str(len(baseline) - 1)], 'logs': failure_excerpt(result['output']), 'baseline': record})
        self.store.update_job(job['id'], baseline=baseline, findings=findings, stage='source discovery')
        # Optional real GitHub issue or CI context, always fetched authoritatively.
        external = {}
        if job.get('issue_number'):
            issue = source.request('GET', f'/repos/{repo}/issues/{job["issue_number"]}').json()
            external['issue'] = {k: issue.get(k) for k in ('number', 'title', 'body', 'updated_at', 'html_url')}
        if job.get('workflow_run_id'):
            run = early_run or source.request('GET', f'/repos/{repo}/actions/runs/{job["workflow_run_id"]}').json()
            if run['head_sha'] != sha:
                raise ValueError('Workflow run does not match the analysis SHA')
            external['ci'] = {'run_id': run['id'], 'url': run['html_url'], 'logs': source.failure_logs(repo, run['id'])}
        query = ' '.join([repo, json.dumps(external), ' '.join(r['content'][:250] for r in history['records'][:5]), 'boundary error validation exception tests'])
        evidence = self.service.index.search(repo, sha, [query], limit=10)
        policy = SimpleNamespace(packages=packages, cloud_allowed=False, policy_version=3)
        # Inference for public source is still opt-in if it leaves this computer.
        policy.cloud_allowed = bool(connection.get('cloud_allowed', False))
        policy.model_provider = connection.get('model_provider')
        provider = policy.model_provider or os.getenv('REPAIR_MODEL_PROVIDER', 'ollama')
        policy.model_name = os.getenv('REPAIR_V3_OLLAMA_MODEL') if provider == 'ollama' else os.getenv('GROQ_MODEL' if provider == 'groq' else 'GEMINI_MODEL')
        from .index import readable
        context_plans = [{k: p.get(k) for k in ('path', 'language', 'framework', 'checks', 'status', 'warnings', 'error')} for p in plans]
        files = [p.relative_to(root) for p in root.rglob('*') if p.is_file() and readable(p.relative_to(root))]
        files.sort(key=lambda p: (p.suffix not in ('.py', '.js', '.ts', '.tsx', '.cpp', '.h', '.hpp', '.go', '.rs', '.java'), len(p.parts), str(p)))
        context = {'repository': repo, 'commit': sha, 'baseline': baseline, 'external': external, 'evidence': evidence, 'plans': context_plans,
                   'source_tree': [p.as_posix() for p in files[:100]]}
        if external or (findings and not job.get('baseline_only')):
            assessment = DiscoveryAssessment(summary='Concrete failure evidence collected. The specialist team will investigate and reproduce it before any repair can be verified.')
            self.store.event(job['id'], 'agent_skipped', {'role': 'discovery agent', 'reason': 'An authoritative report or observed baseline failure already supplies the incident; enqueue it directly for hypothesis-led investigation.'})
            if external.get('ci') and not findings:
                findings.append({'summary': 'GitHub CI failure', 'expected_behavior': 'The configured CI check should pass; reproduce and investigate the reported failure.',
                    'explanation': 'Authoritative CI report, not yet reproduced locally.', 'evidence_refs': [external['ci']['url']], 'logs': external['ci']['logs']})
        elif job.get('baseline_only'):
            assessment = DiscoveryAssessment(summary='Real repository baseline verification completed; model discovery was not requested.', limitations=['No model discovery or repair was run in this baseline-only diagnostic.'])
        else:
            queries = self.cached_task(job, policy, 'discovery queries', context, DiscoveryQueries)
            self.store.event(job['id'], 'discovery_queries', queries.model_dump())
            for query in queries.queries:
                hits = self.service.index.search(repo, sha, [query], limit=8)
                self.store.event(job['id'], 'retrieval_query', {'query': query, 'sources': [h['source'] for h in hits]})
                evidence = list({e['source']: e for e in evidence + hits}.values())
            context['evidence'] = evidence[:24]
            assessment = self.cached_task(job, policy, 'discovery agent', context, DiscoveryAssessment)
        valid = {e['source'] for e in context['evidence']}
        for finding in assessment.findings:
            if not set(finding.evidence_refs).issubset(valid):
                self.store.event(job['id'], 'finding_rejected', {'reason': 'Unknown evidence reference', 'finding': finding.model_dump()})
                continue
            findings.append(finding.model_dump())
        if external.get('issue') and not findings:
            issue = external['issue']
            findings.append({'summary': issue['title'], 'expected_behavior': issue.get('body') or 'Investigate the reported behavior; establish the expected contract from source/docs.',
                             'explanation': 'GitHub report; unconfirmed until reproduction.', 'evidence_refs': [issue['html_url']]})
        incidents = []
        self.store.check_active(job['id'])
        if packages and not job.get('baseline_only'):
            profile = RepositoryProfile(source='github_public', full_name=repo, branch=connection['branch'], packages=packages, enabled=True,
                allowed_paths=['.'], policy_version=3, connection_id=connection['id'], snapshot_sha=sha, cloud_allowed=policy.cloud_allowed,
                evidence_cutoff=cutoff, model_provider=policy.model_provider, model_name=policy.model_name)
            # Preserve historical incident configuration independently of future imports.
            existing_profile = self.store.profile(repo)
            if existing_profile is None or existing_profile.source == 'github_public':
                self.store.save_profile(profile)
            connection['execution_profile'] = profile.model_dump()
            self.store.save_connection(connection)
            for finding in findings[:3]:
                details = {'summary': finding['summary'], 'expected_behavior': finding['expected_behavior'], 'analysis_id': job['id'],
                           'evidence_refs': finding['evidence_refs'], 'logs': finding.get('logs', ''), 'baseline': finding.get('baseline'), 'external': external}
                incident = self.store.enqueue(repo, sha, 'discovery', job['id'] + ':' + digest(json.dumps(finding, sort_keys=True)), details, workflow_version=3)
                self.store.update(incident['id'], profile_snapshot=profile.model_dump(), model_call_limit=64, analysis_id=job['id'],
                                  source_snapshot=str(root), evidence_cutoff=resolved.get('history_cutoff', resolved['commit_time']), publication_target={'upstream': repo, 'base_branch': connection['branch'], 'mode': 'fork_draft_pr'})
                incidents.append(incident['id'])
        limitations = list(dict.fromkeys(assessment.limitations + [p.get('error', '') for p in plans if p.get('error')]))
        if not packages:
            limitations.append('No prepared supported execution environment. Findings have not been reproduced or verified.')
        status = 'COMPLETED' if packages else 'ANALYSIS_ONLY'
        self.store.update_job(job['id'], status=status, error=None, stage='completed', findings=findings[:3], incidents=incidents,
                              summary=assessment.summary, limitations=limitations,
                              result='UNCONFIRMED_FINDINGS' if findings else 'NO_CONFIRMED_DEFECT', baseline=baseline)
        self.store.event(job['id'], 'analysis_completed', {'status': status, 'result': 'UNCONFIRMED_FINDINGS' if findings else 'NO_CONFIRMED_DEFECT', 'incidents': incidents})

    def poll(self):
        from .analysis_models import AnalysisRequest
        for connection in self.store.connections(include_archived=False):
            if not connection.get('watch') or time.time() < connection.get('next_poll', 0):
                continue
            connection['next_poll'] = time.time() + 60
            try:
                source = self.source_factory()
                resolved = source.resolve(connection['full_name'], connection['branch'])
                sha = resolved['sha']
                if connection.get('last_watched_sha') != sha:
                    self.queue_analysis(AnalysisRequest(repository_id=connection['id'], ref=sha), dedup='watch:' + connection['id'] + ':' + sha)
                    connection['last_watched_sha'] = sha
                since = connection.get('watch_since', datetime.fromtimestamp(time.time() - 86400, UTC).isoformat())
                runs = source.request('GET', f'/repos/{connection["full_name"]}/actions/runs', params={'branch': connection['branch'], 'status': 'failure', 'per_page': 10, 'created': '>=' + since}).json()['workflow_runs']
                for run in runs:
                    self.queue_analysis(AnalysisRequest(repository_id=connection['id'], ref=run['head_sha'], workflow_run_id=run['id']),
                                        dedup=f'ci:{connection["id"]}:{run["id"]}:{run.get("run_attempt", 1)}')
                issues = source.request('GET', f'/repos/{connection["full_name"]}/issues', params={'state': 'open', 'since': since, 'per_page': 30}).json()
                for issue in issues:
                    labels = [label['name'].lower() for label in issue.get('labels', [])]
                    if 'pull_request' not in issue and any(label == 'agent:investigate' or 'bug' in label for label in labels):
                        self.queue_analysis(AnalysisRequest(repository_id=connection['id'], ref=sha, issue_number=issue['number']),
                                            dedup=f'issue:{connection["id"]}:{issue["number"]}:{issue["updated_at"]}')
                connection.pop('watch_error', None)
                connection['rate'] = getattr(source, 'rate', {})
            except Exception as exc:  # noqa: BLE001 -- one watched repository must not stop the others
                connection['watch_error'] = redact(str(exc))
                connection['next_poll'] = max(connection['next_poll'], getattr(source, 'retry_at', 0))
            self.store.save_connection(connection)
