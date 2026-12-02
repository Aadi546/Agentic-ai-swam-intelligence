"""Framework-aware v3 team, preserving the historical v1/v2 graphs."""
import json
import shutil
from pathlib import Path

from .adapters import classify_execution, failure_marker, test_command, test_paths
from .models import Diagnosis, RepositoryProfile, Reproduction, SourceRepair, digest
from .runtime import apply_edits, target
from .team import AgentTeam
from .team_models import HypothesisVerdict, TestPlan, ToolAction
from .team_tools import PublicTeamTools, evidence, source_kind


class PublicAgentTeam(AgentTeam):
    max_rounds = 6
    tool_factory = PublicTeamTools
    repair_schema = SourceRepair

    def candidate_feedback(self, previous):
        from .adapters import failure_excerpt
        feedback = super().candidate_feedback(previous)
        if not feedback:
            return None
        verification = previous.get('verification') or {}
        checks = [verification.get('after', {}), *verification.get('checks', [])]
        feedback['verification'] = [{'command': check.get('command'), 'code': check.get('code'),
            'output': failure_excerpt(check.get('output', ''), 2200)} for check in checks if check]
        return feedback

    def context(self, state):
        context = super().context(state)
        observations = state.get('observations', [])
        recent = [e for observation in observations[-2:] for e in observation.get('evidence', [])]
        ordered = {e['id']: e for e in reversed(recent)}
        ordered.update({e['id']: e for e in state.get('evidence', []) if e['id'] not in ordered})
        context['evidence'] = list(ordered.values())[:10]
        context['observations'] = [{'action': o['action'], 'error': o.get('error'),
            'evidence_refs': [e['source'] for e in o.get('evidence', [])]} for o in observations[-3:]]
        import re

        from .adapters import failure_excerpt
        from .runtime import SOURCE, is_test
        objective = dict(context['objective'])
        baseline = objective.get('baseline') or {}
        output = baseline.get('output') or objective.get('logs', '')
        if output:
            objective['logs'] = failure_excerpt(output)
            objective['failing_cases'] = [line.strip() for line in output.splitlines() if re.match(r'\s*\d+\)', line)][:12]
            if baseline:
                objective['baseline'] = {k: v for k, v in baseline.items() if k != 'output'}
        context['objective'] = objective
        if state.get('baseline'):
            profile = self.profile(state)
            root = Path(state['baseline'])
            paths = [e['source'].rpartition(':')[0] for e in ordered.values() if e['kind'] == 'code']
            for package in profile.packages:
                manifest = root / package.path / 'package.json'
                if manifest.exists():
                    try:
                        main = json.loads(manifest.read_text(encoding='utf-8')).get('main', 'index.js')
                        if isinstance(main, str):
                            paths.insert(0, (Path(package.path) / main).as_posix())
                    except (ValueError, OSError):
                        pass
            files = {}
            for path in dict.fromkeys(paths):
                try:
                    file = target(root, path)
                    if file.is_file() and file.suffix in SOURCE and not is_test(profile, path) and file.stat().st_size <= 6000:
                        files[path] = file.read_text(encoding='utf-8')
                except ValueError:
                    continue
                if len(files) >= 3:
                    break
            context['source_files'] = files
        return {**context, 'investigation_round': state.get('round', 0),
                'remaining_evidence_rounds': self.max_rounds - state.get('round', 0)}

    def retrieval(self, state):
        profile = self.profile(state)
        context = {**self.context(state), 'allowed_checks': [{'package_index': i, 'checks': p.checks, 'framework': p.framework, 'language': p.language} for i, p in enumerate(profile.packages)],
                   'tool_contracts': {
                       'run_check': 'Runs the unchanged configured baseline only. It does NOT test proposed edits or missing platform conditions.',
                       'run_diagnostic': 'Supply test_code and package_index. The adapter adds ONE new test in an isolated copy and executes its derived test command offline. Original source cannot be edited. Use it to reproduce a hypothesis-specific condition.',
                       'read_source': 'Read an exact repository path and starting line.',
                       'search_code': 'Rewrite query using symbols from intermediate evidence.',
                       'search_history': 'Search ancestor commit messages; inspect_commit follows an observed SHA.',
                       'read_discussion': 'Follow an observed issue:NUMBER or pull_request:NUMBER.'},
                   'previous_actions': [o['action'] for o in state.get('observations', [])[-3:]]}
        action = self.task(state, 'retrieval agent', context, ToolAction)
        return {'action': action.model_dump()}

    def hypothesis(self, state):
        if not state.get('observations'):
            return super().hypothesis(state)
        verdict = self.task(state, 'hypothesis agent', self.context(state), HypothesisVerdict)
        valid = {ref for e in state['evidence'] for ref in (e['id'], e['source'])}
        if not set(verdict.supporting + verdict.contradicting).issubset(valid):
            return self.stop(state, 'Hypothesis verdict cited an unknown evidence reference')
        if verdict.next_action == 'unresolved':
            return self.stop(state, verdict.reason)
        ledger = json.loads(json.dumps(state['hypotheses']))
        hypotheses = {h['id']: h for h in ledger['hypotheses']}
        if not set(verdict.contradicted_hypotheses).issubset(hypotheses):
            return self.stop(state, 'Hypothesis verdict rejected an unknown competing theory')
        selected = hypotheses.get(verdict.selected_hypothesis)
        if verdict.selected_hypothesis is not None and selected is None:
            return self.stop(state, 'Hypothesis verdict selected an unknown competing theory')
        if selected:
            selected.update(explanation=verdict.cause, supporting=verdict.supporting, contradicting=verdict.contradicting)
        if verdict.contradicting:
            for identifier in verdict.contradicted_hypotheses:
                hypotheses[identifier].update(status='rejected', contradicting=verdict.contradicting)
        current = {ref for e in state['evidence'] if e['kind'] in ('code', 'runtime', 'experiment') for ref in (e['id'], e['source'])}
        ready = verdict.next_action == 'test' and selected is not None and bool(set(verdict.supporting) & current)
        if selected:
            selected['status'] = 'supported' if ready else 'open'
        ledger.update(hypotheses=list(hypotheses.values()), selected_hypothesis=verdict.selected_hypothesis,
                      next_action='ready' if ready else 'evidence', brief=verdict.cause + ' ' + verdict.reason)
        self.service.store.update(state['id'], hypotheses=ledger, stage='hypothesis')
        if ready:
            return {'hypotheses': ledger, 'route': 'tests'}
        if state['round'] >= self.max_rounds:
            return self.stop(state, 'Investigation exhausted or evidence insufficient: ' + verdict.reason)
        return {'hypotheses': ledger, 'route': 'retrieval'}

    def profile(self, state):
        incident = self.incident(state)
        saved = incident.get('profile_snapshot')
        profile = RepositoryProfile.model_validate(saved) if saved else self.service.store.profile(incident['repo'])
        current = self.service.store.profile(incident['repo'])
        if profile is None or (current is not None and not current.enabled):
            raise ValueError('Repository is disabled')
        from .adapters import original_test_paths
        source = incident.get('source_snapshot') or state.get('baseline')
        if source and Path(source).is_dir():
            profile = profile.model_copy(update={'packages': [p.model_copy(update={'test_paths': list(dict.fromkeys(p.test_paths + original_test_paths(Path(source) / p.path)))}) for p in profile.packages]})
        return profile

    def author_context(self, state):
        context = self.context(state)
        profile, root = self.profile(state), Path(state['baseline'])
        contracts = []
        for package in profile.packages:
            for path in package.test_paths:
                file = root / package.path / path
                if file.is_file() and file.stat().st_size <= 8000:
                    contracts.append({'path': file.relative_to(root).as_posix(), 'content': file.read_text(encoding='utf-8')})
        context['original_test_contracts'] = contracts[:3]
        # Full small source files and original tests already supply these excerpts.
        supplied = set(context.get('source_files', {})) | {c['path'] for c in contracts}
        context['evidence'] = [e for e in context['evidence'] if e['source'].rpartition(':')[0] not in supplied]
        context.pop('observations', None)
        return context

    def prepare(self, state):
        profile, incident = self.profile(state), self.incident(state)
        root = self.service.artifact_dir(state['id']) / 'baseline'
        if not root.exists():
            if incident.get('source_snapshot'):
                source = Path(incident['source_snapshot']).resolve()
                if not source.is_relative_to((self.service.root / 'analyses').resolve()) or not source.is_dir():
                    raise ValueError('Analysis snapshot is unavailable')
                shutil.copytree(source, root)
            else:
                self.service.source_for(profile).snapshot(profile.full_name, incident['sha'], root)
                self.service.index.build(profile.full_name, incident['sha'], root)
        snapshot_info = root.parent / 'snapshot.coverage.json'
        if snapshot_info.exists() and json.loads(snapshot_info.read_text(encoding='utf-8')).get('partial'):
            return self.stop(state, 'Partial source snapshots support analysis only; verified repair is disabled')
        memories = [{'source': 'incident:' + m['id'], 'content': json.dumps(m)} for m in self.service.store.memories(profile.full_name)]
        if memories:
            self.service.index.add_records(profile.full_name, incident['sha'], memories)
        hits = self.service.index.search(profile.full_name, incident['sha'], [json.dumps(incident['details'])], limit=10)
        records = []
        for hit in hits:
            item = evidence(hit['source'], source_kind(hit['source']), hit['content'], hit.get('commit') or incident['sha'])
            item.url, item.timestamp = hit.get('url'), hit.get('timestamp')
            if item.kind in ('code', 'documentation'):
                path, _, line = hit['source'].rpartition(':')
                if profile.source in ('github', 'github_public'):
                    item.url = f'https://github.com/{profile.full_name}/blob/{incident["sha"]}/{path}#L{line}'
            records.append(item.model_dump())
        details = incident['details']
        if details.get('logs') or details.get('stack_trace'):
            records.append(evidence('runtime:' + state['id'], 'runtime', json.dumps(details), incident['sha']).model_dump())
        diagnosis = self.task(state, 'triage', {'incident': details, 'evidence': records}, Diagnosis)
        if diagnosis.classification != 'application':
            return self.stop(state, diagnosis.summary)
        self.service.store.update(state['id'], status='RUNNING', stage='hypothesis')
        return {'baseline': str(root), 'evidence': records, 'round': 0, 'observations': [], 'candidates': {},
                'revisions': {'A': 0, 'B': 0}, 'feedback': [], 'status': 'RUNNING'}

    def tests(self, state):
        feedback = None
        for attempt in range(2):
            try:
                result = self.plan_tests({**state, 'test_attempt': attempt, 'test_feedback': feedback})
            except (ValueError, SyntaxError, OSError) as exc:
                result = {'test_failure': str(exc)}
            if 'test_failure' not in result:
                return result
            feedback = result['test_failure']
            self.service.store.event(state['id'], 'test_plan_rejected', {'attempt': attempt + 1, 'feedback': feedback})
        return self.stop(state, 'Test Agent could not establish a valid frozen bundle: ' + str(feedback))

    def test_failure(self, reason, observation=None):
        return {'test_failure': reason + ('\n' + json.dumps(observation)[:4000] if observation else '')}

    def plan_tests(self, state):
        if state.get('bundle'):
            return {}
        profile, incident = self.profile(state), self.incident(state)
        baseline = Path(state['baseline'])
        checks = self.all_checks(state, baseline, incident['sha'])
        reproduction = None
        offset = 0
        for package in profile.packages:
            for command in package.checks:
                result = checks[offset]
                offset += 1
                marker = failure_marker(result['output'])
                if classify_execution(result, package) == 'defect' and marker and reproduction is None:
                    confirmation = self.execute_cached(state, baseline, package, command, incident['sha'] + ':flakiness-confirmation')
                    if classify_execution(confirmation, package) != 'defect' or marker not in confirmation['output']:
                        return self.test_failure('Baseline failure is not stable on repeated execution; possible flaky test', confirmation)
                    reproduction = Reproduction(command=command, package=package.path, failure_marker=marker, explanation='Repeated unchanged repository check failure')
        paths, commands = [], []
        for package in profile.packages:
            for path in test_paths(package):
                if target(baseline, path).exists():
                    stem, suffix = path.rsplit('.', 1)
                    path = stem + '_' + state['id'][:8] + '.' + suffix
                paths.append(path)
                commands.append({'path': path, 'package': package.path, 'framework': package.framework, 'command': test_command(package, path)})
        context = {**self.context(state), 'profile': profile.model_dump(), 'baseline_checks': checks,
                   'existing_reproduction': reproduction.model_dump() if reproduction else None,
                   'new_test_paths': paths, 'test_commands': commands, 'previous_test_feedback': state.get('test_feedback'), 'test_attempt': state.get('test_attempt')}
        plan = self.task(state, 'test agent', context, TestPlan)
        reproduction = reproduction or plan.reproduction
        if reproduction is None:
            return self.test_failure('No executable reproduction was established')
        package = next((p for p in profile.packages if p.path == reproduction.package), None)
        allowed = [c['command'] for c in commands if c['package'] == reproduction.package]
        if package is None or reproduction.command not in package.checks + allowed:
            return self.test_failure('Reproduction command is outside the detected adapter policy')
        edits = reproduction.edits + plan.challenge_edits + plan.preservation_edits
        if any(e.path not in paths or e.before is not None for e in edits):
            return self.test_failure('The Test Agent must add only proposed new test paths')
        test_root = self.service.artifact_dir(state['id']) / 'test-baseline'
        if test_root.exists():
            shutil.rmtree(test_root)
        shutil.copytree(baseline, test_root)
        apply_edits(test_root, edits, profile, tests_only=True)
        files = {e.path: target(test_root, e.path).read_text(encoding='utf-8') for e in edits}
        bundle_hash = digest(json.dumps({'files': files, 'reproduction': reproduction.model_dump()}, sort_keys=True))
        before = self.execute_cached(state, test_root, package, reproduction.command, bundle_hash + ':baseline')
        if classify_execution(before, package) != 'defect' or reproduction.failure_marker not in before['output']:
            return self.test_failure('The frozen test bundle did not reproduce an application defect', before)
        extras = []
        for edit in plan.challenge_edits + plan.preservation_edits:
            entry = next(c for c in commands if c['path'] == edit.path)
            owner = next(p for p in profile.packages if p.path == entry['package'])
            extras.append({'package': owner.path, 'command': entry['command']})
            if edit in plan.preservation_edits:
                result = self.execute_cached(state, test_root, owner, entry['command'], bundle_hash + ':baseline')
                if classify_execution(result, owner) != 'passed':
                    return self.test_failure('Behavior preservation test must pass on the original snapshot', result)
        bundle = {'hash': bundle_hash, 'files': files, 'reproduction': reproduction.model_dump(), 'before': before,
                  'extra_commands': extras, 'explanation': plan.explanation}
        self.write(state, 'test-bundle.json', bundle)
        self.service.store.update(state['id'], test_bundle={'hash': bundle_hash, 'files': list(files)}, stage='authors')
        return {'bundle': bundle}
