"""Measure already-installed local models on one real source repair, without publication."""
import argparse
import json
import re
import shutil
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

from .adapters import failure_excerpt
from .local_setup import configure_path
from .models import RepositoryProfile, SourceRepair
from .runtime import apply_edits
from .service import RepairService


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source-run', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    configure_path()
    load_dotenv()
    original = RepairService(args.source_run)
    incident = next(i for i in original.store.incidents() if i.get('source_snapshot'))
    baseline = Path(incident['source_snapshot'])
    store = RepairService(args.output)
    with httpx.Client(timeout=10, trust_env=False) as client:
        names = [m['name'] for m in client.get('http://127.0.0.1:11434/api/tags').json()['models']]
    selected = [n for n in names if n.startswith(('llama3.2:', 'qwen3.5:4b', 'qwen2.5-coder:7b'))]
    selected.sort(key=lambda n: (not n.startswith('llama3.2:'), not n.startswith('qwen3.5:')))
    output = incident['details']['baseline']['output']
    context = {'objective': 'Repair the actual failing repository tests while preserving normal numeric strings and numbers. Never edit tests or dependencies.',
               'failing_cases': [line.strip() for line in output.splitlines() if re.match(r'\s*\d+\)', line)],
               'observed_failure': failure_excerpt(output, 2000), 'source_files': {'index.js': (baseline / 'index.js').read_text(encoding='utf-8')}}
    context['original_test_contracts'] = [{'path': 'test.js', 'content': (baseline / 'test.js').read_text(encoding='utf-8')}]
    rows = []
    for number, name in enumerate(selected):
        profile = RepositoryProfile.model_validate(incident['profile_snapshot']).model_copy(update={'model_name': name, 'model_provider': 'ollama'})
        job = store.store.create_job('diagnostic', {'workflow_version': 3, 'model_calls': 0, 'status': 'RUNNING'})
        started, row = time.monotonic(), {'model': name}
        print('Checking ' + name, flush=True)
        try:
            proposal = store.gateway.ask(job['id'], profile, 'repair author A', context, SourceRepair)
            root = store.root / ('candidate-' + str(number))
            shutil.copytree(baseline, root)
            apply_edits(root, proposal.edits, profile, source_only=True)
            checks = [store.runner.execute(root, package, command).model_dump() for package in profile.packages for command in package.checks]
            if any(r['code'] != 0 for r in checks):
                revised = {**context, 'previous_own_candidate': {'proposal': proposal.model_dump(),
                    'verification': [{'code': r['code'], 'output': failure_excerpt(r['output'])} for r in checks]}}
                proposal = store.gateway.ask(job['id'], profile, 'repair author A', revised, SourceRepair)
                root = store.root / ('candidate-' + str(number) + '-revision')
                shutil.copytree(baseline, root)
                apply_edits(root, proposal.edits, profile, source_only=True)
                checks = [store.runner.execute(root, package, command).model_dump() for package in profile.packages for command in package.checks]
            row.update(schema_valid=True, verified=all(r['code'] == 0 for r in checks), checks=checks, proposal=proposal.model_dump())
        except Exception as exc:  # noqa: BLE001 -- report failed model trials
            row.update(verified=False, error=str(exc))
        row['elapsed_seconds'] = round(time.monotonic() - started, 3)
        row['model_calls'] = store.store.job(job['id'])['model_calls']
        store.store.update_job(job['id'], status='COMPLETED', result=row)
        rows.append(row)
        (store.root / 'results.json').write_text(json.dumps(rows, indent=2), encoding='utf-8')
        print(json.dumps({k: v for k, v in row.items() if k not in ('checks', 'proposal')}), flush=True)


if __name__ == '__main__':
    main()
