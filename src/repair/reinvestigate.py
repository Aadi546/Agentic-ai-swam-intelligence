"""Reinvestigate an unchanged, prepared real snapshot; never approve or publish."""
import argparse
import json
import os
import shutil
import time

from dotenv import load_dotenv

from .local_setup import configure_path
from .models import RepositoryProfile
from .service import RepairService
from .store import worker_lock


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--source-run', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--provider', choices=['ollama', 'groq', 'gemini'], default='ollama')
    parser.add_argument('--allow-public-cloud', action='store_true')
    args = parser.parse_args()
    if args.provider != 'ollama' and not args.allow_public_cloud:
        parser.error('Cloud inference requires --allow-public-cloud')
    configure_path()
    load_dotenv()
    original = RepairService(args.source_run)
    prior = next(i for i in original.store.incidents() if i.get('source_snapshot'))
    if prior['profile_snapshot']['source'] != 'github_public':
        parser.error('Only previously imported public GitHub snapshots are supported')
    service = RepairService(args.output, semantic=os.getenv('REPAIR_SEMANTIC_SEARCH') == 'true')
    with worker_lock(service.root / 'worker.lock'):
        old_analysis = original.store.job(prior.get('analysis_id') or prior['details']['analysis_id'])
        analysis = service.store.create_job('analysis', {'status': 'COMPLETED', 'stage': 'reinvestigation',
            **{k: v for k, v in old_analysis.items() if k not in ('id', 'status', 'kind', 'model_calls', 'incidents')},
            'reused_preparation': str(original.root.resolve()), 'model_calls': 0})
        root = service.root / 'analyses' / analysis['id'] / 'source'
        shutil.copytree(prior['source_snapshot'], root)
        profile = RepositoryProfile.model_validate(prior['profile_snapshot']).model_copy(update={
            'cloud_allowed': args.allow_public_cloud, 'model_provider': args.provider,
            'model_name': os.getenv({'ollama': 'REPAIR_V3_OLLAMA_MODEL', 'groq': 'GROQ_MODEL', 'gemini': 'GEMINI_MODEL'}[args.provider])})
        service.store.save_profile(profile)
        connection = original.store.connection(profile.connection_id)
        connection.update(model_provider=args.provider, cloud_allowed=args.allow_public_cloud,
            execution_profile=profile.model_dump(), last_analysis_id=analysis['id'], watched=False)
        service.store.save_connection(connection)
        service.index.build(prior['repo'], prior['sha'], root)
        history = original.store.get(old_analysis['history_cache_key'])
        service.index.add_records(prior['repo'], prior['sha'], history['records'])
        service.store.put(old_analysis['history_cache_key'], history)
        incident = service.store.enqueue(prior['repo'], prior['sha'], prior['trigger'], 'reinvestigation:' + analysis['id'],
            {**prior['details'], 'analysis_id': analysis['id']}, workflow_version=3)
        service.store.update(incident['id'], profile_snapshot=profile.model_dump(), model_call_limit=64,
            source_snapshot=str(root.resolve()), analysis_id=analysis['id'], evidence_cutoff=prior.get('evidence_cutoff'),
            publication_target=prior.get('publication_target'))
        service.store.update_job(analysis['id'], incidents=[incident['id']])
        service.store.event(incident['id'], 'preparation_reused', {'source_run': str(original.root.resolve()),
            'sha': prior['sha'], 'note': 'Unchanged imported source and recorded environment; agent tasks are new.'})
        print(json.dumps({'incident': incident['id'], 'provider': args.provider, 'model': profile.model_name}), flush=True)
        started = time.monotonic()
        service.work_once()
        result = service.store.incident(incident['id'])
        report = {k: result.get(k) for k in ('id', 'repo', 'sha', 'status', 'reason', 'model_calls', 'model_name', 'input_tokens', 'output_tokens', 'selection')}
        report['elapsed_seconds'] = round(time.monotonic() - started, 2)
        report['publication'] = 'Not attempted; exact human approval required.'
        (service.root / ('reinvestigation-' + incident['id'] + '.json')).write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
