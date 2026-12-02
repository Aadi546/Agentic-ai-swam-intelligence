import json
import subprocess

import pytest

from src.repair.monitor import RuntimeMonitor
from src.repair.service import RepairService
from src.repair.team_models import RuntimeEvent


def test_collector_only_accepts_events_bound_to_its_container(tmp_path, monkeypatch):
    service = RepairService(tmp_path / 'state')
    body = {'id': 'one', 'repo': 'own/service', 'commit': 'a' * 40, 'active': True, 'container': 'sre-service-one', 'last_poll': '2026-11-19T00:00:00Z'}
    service.store.save_deployment(body)
    event = RuntimeEvent(event_id='event1', deployment_id='one', commit='a' * 40, error_type='TypeError', message='failure', timestamp='2026-11-19T01:00:00Z')
    correct = {'kind': 'runtime_event', **event.model_dump()}
    spoof = {**correct, 'deployment_id': 'other'}
    output = '\n'.join('2026-11-19T01:00:00Z ' + json.dumps(e) for e in (correct, spoof))
    monkeypatch.setattr('src.repair.monitor.subprocess.run', lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, output, ''))
    RuntimeMonitor(service).collect_once()
    RuntimeMonitor(service).collect_once()
    assert len(service.store.incidents()) == 1
    assert service.store.incidents()[0]['occurrences'] == 1
    assert service.store.deployment('one')['invalid_events'] == 2


def test_unknown_or_inactive_deployment_cannot_enqueue(tmp_path):
    service = RepairService(tmp_path / 'state')
    event = RuntimeEvent(event_id='x', deployment_id='missing', commit='a' * 40, error_type='E', message='e', timestamp='2026-11-19T00:00:00Z')
    with pytest.raises(KeyError):
        service.store.runtime_incident(event)
    service.store.save_deployment({'id': 'missing', 'repo': 'a/b', 'commit': 'a' * 40, 'active': False})
    with pytest.raises(ValueError):
        service.store.runtime_incident(event)
