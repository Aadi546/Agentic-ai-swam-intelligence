"""Fair unpublished trials on pinned real source; private checks never enter agent context."""
import argparse
import json
import os
import shutil
import time
from pathlib import Path

from dotenv import load_dotenv
from pydantic import Field

from .adapters import classify_execution, package_from_plan, test_command, test_paths
from .analysis import RepositoryAnalyser
from .analysis_models import ImportRequest
from .evaluate import BaselineProposal
from .local_setup import configure_path
from .models import Contract, Edit, RepositoryProfile, safe_path
from .public_github import repository_name
from .runtime import apply_edits, changes, is_test, target
from .service import RepairService


class RealCase(Contract):
    id: str = Field(pattern=r'^[A-Za-z0-9_-]+$')
    repository: str
    sha: str = Field(pattern=r'^[a-f0-9]{40}$')
    objective: str = Field(min_length=10)
    provenance: str
    private_tests: dict[str, str] = Field(min_length=1)


def private_acceptance(service, root, profile, files, tests):
    destination = service.root / 'private-acceptance'
    shutil.copytree(root, destination)
    for path, content in files.items():
        file = target(destination, path)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding='utf-8')
    results = []
    for path, content in tests.items():
        safe_path(path)
        if not is_test(profile, path) or target(destination, path).exists():
            raise ValueError('Private acceptance must add a distinct registered test file')
        apply_edits(destination, [Edit(path=path, after=content)], profile, tests_only=True)
        owners = [p for p in profile.packages if p.path == '.' or path.startswith(p.path.rstrip('/') + '/')]
        owner = max(owners, key=lambda p: len(p.path))
        result = service.runner.execute(destination, owner, test_command(owner, path)).model_dump()
        results.append(result)
    return all(r['code'] == 0 for r in results), results


def run_trial(case, directory, mode, prepared, semantic=False):
    started = time.monotonic()
    directory = Path(directory)
    service = RepairService(directory, semantic=semantic, workflow_version=3 if mode == 'team' else 1)
    source = directory / 'analyses/evaluation/source'
    shutil.copytree(prepared['source'], source)
    packages = [package_from_plan(p) for p in prepared['plans'] if p.get('status') == 'READY']
    if not packages:
        return {'case': case.id, 'mode': mode, 'status': 'ENVIRONMENT_BLOCKED', 'verified': False, 'held_out_passed': None, 'plans': prepared['plans']}
    if mode == 'v1' and any(p.language == 'cpp' or p.framework not in ('pytest', 'node') for p in packages):
        return {'case': case.id, 'mode': mode, 'status': 'UNSUPPORTED_BASELINE', 'verified': False, 'held_out_passed': None,
                'reason': 'The unchanged v1 workflow does not implement this framework. Exclude it from paired accuracy comparisons.'}
    profile = RepositoryProfile(source='github_public', full_name=case.repository, branch=prepared['branch'], packages=packages,
        enabled=True, allowed_paths=['.'], policy_version=3, snapshot_sha=case.sha, evidence_cutoff=prepared['cutoff'])
    service.store.save_profile(profile)
    service.index.build(case.repository, case.sha, source)
    service.index.add_records(case.repository, case.sha, prepared['history'])
    item = service.store.enqueue(case.repository, case.sha, 'evaluation', case.id, {'summary': case.objective}, workflow_version=3 if mode == 'team' else 1)
    service.store.update(item['id'], profile_snapshot=profile.model_dump(), source_snapshot=str(source.resolve()), model_call_limit=64, max_candidates=4)
    files = None
    if mode in ('team', 'v1'):
        if mode == 'v1':
            real_source = service.source_for(profile)
            real_source.snapshot = lambda repo, sha, destination: shutil.copytree(source, destination)
            service.source_for = lambda _: real_source
        service.work_once()
        outcome = service.store.incident(item['id'])
        if outcome['status'] == 'AWAITING_APPROVAL':
            files = outcome['candidate']['files']
    else:
        paths, commands = [], []
        for package in packages:
            for path in test_paths(package):
                paths.append(path)
                commands.append({'path': path, 'package': package.path, 'command': test_command(package, path), 'framework': package.framework})
        context = {'objective': case.objective, 'profile': profile.model_dump(), 'new_test_paths': paths, 'test_commands': commands,
                   'evidence': service.index.search(case.repository, case.sha, [case.objective], limit=12)}
        try:
            for attempt in range(4):
                proposal = service.gateway.ask(item['id'], profile, 'single repair agent', context, BaselineProposal)
                package = next(p for p in packages if p.path == proposal.reproduction.package)
                allowed = package.checks + [c['command'] for c in commands if c['package'] == package.path]
                if proposal.reproduction.command not in allowed or any(e.path not in paths for e in proposal.reproduction.edits):
                    context['feedback'] = 'Select a supplied exact test command and a new test path'
                    continue
                workspace = directory / ('candidate-' + str(attempt))
                shutil.copytree(source, workspace)
                apply_edits(workspace, proposal.reproduction.edits, profile, tests_only=True)
                before = service.runner.execute(workspace, package, proposal.reproduction.command).model_dump()
                if classify_execution(before, package) != 'defect' or proposal.reproduction.failure_marker not in before['output']:
                    context['feedback'] = {'invalid_reproduction': before}
                    continue
                apply_edits(workspace, proposal.repair.edits, profile, source_only=True)
                checks = [service.runner.execute(workspace, p, command).model_dump() for p in packages for command in p.checks]
                checks.append(service.runner.execute(workspace, package, proposal.reproduction.command).model_dump())
                if all(r['code'] == 0 for r in checks):
                    files = changes(source, workspace, [path for p in packages for path in p.configuration_paths])[0]
                    break
                context['feedback'] = checks
            service.store.update(item['id'], status='VERIFIED' if files else 'NEEDS_HUMAN')
        except Exception as exc:  # noqa: BLE001 -- failed trials are measured results, never silently omitted
            service.finish(item['id'], 'BLOCKED', reason=str(exc))
        outcome = service.store.incident(item['id'])
    held_out, private_results = (None, []) if files is None else private_acceptance(service, source, profile, files, case.private_tests)
    return {'case': case.id, 'repository': case.repository, 'sha': case.sha, 'mode': mode, 'status': outcome['status'],
            'verified': files is not None, 'held_out_passed': held_out, 'regression_detected': files is not None and held_out is False,
            'model_calls': outcome['model_calls'], 'input_tokens': outcome.get('input_tokens', 0), 'output_tokens': outcome.get('output_tokens', 0),
            'elapsed_seconds': round(time.monotonic() - started, 3), 'reason': outcome.get('reason'),
            'review_rejections': sum(e['kind'] == 'candidate reviewer' and e['body'].get('decision') != 'accept' for e in service.store.events(item['id'], limit=1000)),
            'private_results': private_results, 'incident_id': item['id'], 'publication': 'Never attempted'}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cases', required=True, help='Local JSON manifest outside all indexed source snapshots')
    parser.add_argument('--output', required=True, help='New output directory')
    parser.add_argument('--modes', nargs='+', choices=['rag', 'v1', 'team'], default=['rag', 'team'])
    parser.add_argument('--repeats', type=int, default=1)
    parser.add_argument('--lexical-only', action='store_true')
    args = parser.parse_args()
    configure_path()
    load_dotenv()
    root = Path(args.output)
    root.mkdir(parents=True, exist_ok=False)
    rows = []
    for case in [RealCase.model_validate(item) for item in json.loads(Path(args.cases).read_text(encoding='utf-8'))]:
        case.repository = repository_name(case.repository)
        prep = RepairService(root / ('prepare-' + case.id), semantic=False)
        analyser = RepositoryAnalyser(prep)
        imported = analyser.queue_import(ImportRequest(url=case.repository, ref=case.sha))
        analyser.work_once()
        imported = prep.store.job(imported['id'])
        if imported['status'] != 'COMPLETED':
            raise RuntimeError(imported.get('error'))
        prep.store.update_job(imported['analysis_id'], baseline_only=True)
        analyser.work_once()
        result = prep.store.job(imported['analysis_id'])
        if result['status'] == 'BLOCKED':
            raise RuntimeError(result.get('error'))
        prepared = {'source': prep.root / 'analyses' / result['id'] / 'source', 'plans': result['plans'],
                    'branch': prep.store.connections()[0]['branch'], 'cutoff': prep.store.connections()[0]['history_cutoff'],
                    'history': prep.store.get(result['history_cache_key'])['records']}
        for repeat in range(args.repeats):
            for mode in args.modes:
                row = run_trial(case, root / f'{case.id}-{mode}-{repeat}', mode, prepared,
                                semantic=not args.lexical_only and os.getenv('REPAIR_SEMANTIC_SEARCH') == 'true')
                rows.append(row)
                (root / 'results.json').write_text(json.dumps(rows, indent=2), encoding='utf-8')
                print(json.dumps(row), flush=True)


if __name__ == '__main__':
    main()
