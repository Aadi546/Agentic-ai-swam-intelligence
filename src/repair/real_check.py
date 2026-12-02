"""Read real GitHub repositories, prepare environments and record measured outcomes. Never publish."""
import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv

from .analysis import RepositoryAnalyser
from .analysis_models import ImportRequest
from .local_setup import configure_path
from .service import RepairService
from .store import worker_lock


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('repositories', nargs='+', help='owner/repository or URL, optionally followed by @reference')
    parser.add_argument('--output', required=True)
    parser.add_argument('--baseline-only', action='store_true')
    parser.add_argument('--repair', action='store_true', help='Run real agent investigations to approval, never approve or publish')
    parser.add_argument('--lexical-only', action='store_true')
    args = parser.parse_args()
    configure_path()
    load_dotenv()
    service = RepairService(args.output, semantic=not args.lexical_only and os.getenv('REPAIR_SEMANTIC_SEARCH') == 'true')
    analyser = RepositoryAnalyser(service)
    with worker_lock(service.root / 'worker.lock'):
        service.store.recover()
        for value in args.repositories:
            name, separator, ref = value.partition('@')
            imported = analyser.queue_import(ImportRequest(url=name, ref=ref if separator else None))
            analyser.work_once()
            imported = service.store.job(imported['id'])
            print(json.dumps({'import': imported}), flush=True)
            if imported['status'] != 'COMPLETED':
                continue
            if args.baseline_only:
                service.store.update_job(imported['analysis_id'], baseline_only=True)
            analyser.work_once()
            analysis = service.store.job(imported['analysis_id'])
            print(json.dumps({'analysis': analysis}), flush=True)
            if args.repair:
                while service.work_once():
                    result = service.store.incidents()[0]
                    print(json.dumps({'incident': {k: result.get(k) for k in ('id', 'repo', 'status', 'reason', 'model_calls', 'selection')}}), flush=True)
        report = {'analyses': service.store.jobs('analysis'), 'incidents': service.store.incidents(),
                  'publication': 'Not attempted. Human approval is required.'}
        path = Path(args.output) / 'real-validation.json'
        path.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('Report: ' + str(path.resolve()), flush=True)


if __name__ == '__main__':
    main()
