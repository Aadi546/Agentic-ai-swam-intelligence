"""Real HTTP → container log → incident → optional agent-team rehearsal."""
import argparse
import json
import os
import subprocess
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

from .local_setup import configure_path
from .managed_demo import prepare_demo
from .monitor import RuntimeMonitor
from .service import RepairService
from .store import worker_lock


def request_ready(url):
    with httpx.Client(timeout=4, trust_env=False) as client:
        for _ in range(40):
            try:
                return client.get(url)
            except httpx.TransportError:
                time.sleep(0.5)
    raise RuntimeError("Application container did not become reachable")


def main():
    load_dotenv()
    configure_path()
    parser = argparse.ArgumentParser()
    parser.add_argument("language", choices=["python", "node"])
    parser.add_argument("--repair", action="store_true")
    parser.add_argument("--directory", default="data/repair/live-check")
    args = parser.parse_args()
    info = subprocess.run(['podman', 'info', '--format=json'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=20)
    if info.returncode:
        subprocess.run(['podman', 'machine', 'start'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=120)
    subprocess.run(['ollama', 'list'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=30)
    service = RepairService(args.directory, semantic=os.getenv("REPAIR_SEMANTIC_SEARCH") == "true")
    monitor = RuntimeMonitor(service)
    suffix = '/?subtotal=100' if args.language == 'python' else '/?sku=unknown'
    healthy = prepare_demo(service, args.language, False)
    deployment = monitor.start(healthy.full_name)
    try:
        assert request_ready(deployment['url'] + suffix).status_code == 200
    finally:
        monitor.stop(deployment['id'])
    faulty = prepare_demo(service, args.language, True)
    deployment = monitor.start(faulty.full_name)
    try:
        assert request_ready(deployment['url'] + suffix).status_code == 500
        for _ in range(10):
            monitor.collect_once()
            incidents = [i for i in service.store.incidents() if i['sha'] == deployment['commit'] and i['trigger'] == 'runtime']
            if incidents:
                break
            time.sleep(0.5)
        assert incidents, 'Runtime failure was not collected'
        item = incidents[0]
        print(json.dumps({'monitoring': 'passed', 'incident': item['id'], 'commit': item['sha'], 'workflow_version': item['workflow_version']}), flush=True)
        if args.repair:
            with worker_lock(service.root / 'worker.lock'):
                while service.store.incident(item['id'])['status'] == 'QUEUED':
                    service.work_once()
            result = service.store.incident(item['id'])
            report = {k: result.get(k) for k in ('id', 'status', 'reason', 'model_calls', 'selection')}
            (Path(args.directory) / 'live-result.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
            print(json.dumps(report, indent=2), flush=True)
            if result['status'] != 'AWAITING_APPROVAL':
                raise SystemExit(1)
    finally:
        monitor.stop(deployment['id'])


if __name__ == '__main__':
    main()
