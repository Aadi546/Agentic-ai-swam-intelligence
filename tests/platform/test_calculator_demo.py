"""Calculator scenario dispatch, isolation and API/UI boundaries."""
from pathlib import Path

import pytest

from src.repair.analysis import RepositoryAnalyser
from src.repair.calculator_demo import CalculatorDemo
from src.repair.ci_demo import CIDemo
from src.repair.models import Execution
from src.repair.service import RepairService


class CalculatorRunner:
    def execute(self, root, package, command):
        broken = 'def subtract(a, b):\n    return a + b' in (Path(root) / 'src/calculator.py').read_text()
        return Execution(command=command, code=1 if broken else 0,
                         output='FAILED tests/test_calculator.py::test_subtract - assert 11 == 5' if broken else '9 passed')


def test_calculator_dispatch_merge_gate_and_independent_reset(tmp_path, monkeypatch):
    monkeypatch.setattr('src.repair.environments.EnvironmentBuilder.base', lambda self, language: 'test-image')
    service = RepairService(tmp_path, runner=CalculatorRunner())
    demo = CalculatorDemo(service)
    initial = demo.create()
    analyser = RepositoryAnalyser(service)
    analyser.work_once()
    assert demo.current()['baseline']['passed']
    checkout = CIDemo(service)
    assert checkout.current() is None
    with pytest.raises(KeyError):
        checkout.state(initial['id'])
    for op in ('submit_A', 'merge_A', 'submit_B', 'merge_B'):
        demo.action(initial['id'], op)
        analyser.work_once()
    state = demo.current()
    assert state['contributions']['A']['status'] == 'MERGED'
    assert state['contributions']['B']['status'] == 'FAILED'
    assert 'Merge blocked' in state['job']['error']
    demo.action(initial['id'], 'investigate')
    analyser.work_once()
    state = demo.current()
    assert 'subtract(8, 3)' in state['incident']['details']['summary']
    assert demo.service.profile_for(state['incident']).local_root.endswith('repair-source')
    demo.create(reset=True)
    assert service.store.incident(state['incident']['id'])['status'] == 'CANCELLED'
    assert checkout.current() is None


def test_calculator_navigation_uses_separate_endpoint(monkeypatch):
    from streamlit.testing.v1 import AppTest
    calls = []
    def backend(method, path, **kwargs):
        calls.append(path)
        return None if path in ('/ci-demo', '/calculator-demo') else {'connected': False} if path == '/github/connection' else []
    monkeypatch.setattr('src.repair.dashboard_client.call_api', backend)
    app = AppTest.from_file(str(Path('dashboard/app.py').resolve())).run()
    calls.clear()
    app.radio(key='workspace').set_value('Calculator CI').run()
    assert not app.exception
    assert calls == ['/calculator-demo']
    assert app.title[0].value == 'Calculator CI Demo'


def test_calculator_api_is_authenticated_and_keeps_checkout_separate(tmp_path, monkeypatch):
    import asyncio
    import httpx
    from src.repair.api import create_app
    monkeypatch.setenv('REPAIR_API_TOKEN', 'calculator-test')
    monkeypatch.setattr('src.repair.environments.EnvironmentBuilder.base', lambda self, language: 'test-image')
    service = RepairService(tmp_path, runner=CalculatorRunner())
    app = create_app(service=service)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            assert (await client.get('/calculator-demo')).status_code == 401
            client.headers['Authorization'] = 'Bearer calculator-test'
            session = (await client.post('/calculator-demo')).json()
            RepositoryAnalyser(service).work_once()
            assert (await client.get('/calculator-demo')).json()['baseline']['passed']
            assert (await client.get('/ci-demo')).json() is None
            wrong = await client.post('/ci-demo/' + session['id'] + '/actions', json={'operation': 'submit_A'})
            assert wrong.status_code == 404
    asyncio.run(check())
