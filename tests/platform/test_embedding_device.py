import httpx
import pytest

from src.repair.index import OllamaEmbeddings


@pytest.mark.parametrize('device,options', [('auto', {'num_gpu': 999}), ('cpu', {'num_gpu': 0})])
def test_embedding_device_preserves_model_and_input(monkeypatch, device, options):
    monkeypatch.setenv('REPAIR_EMBEDDING_DEVICE', device)
    def post(url, **kwargs):
        assert kwargs['json'].get('options') == options
        assert kwargs['json']['input'] == ['example']
        assert kwargs['trust_env'] is False
        return httpx.Response(200, json={'embeddings': [[1, 0]]}, request=httpx.Request('POST', url))
    monkeypatch.setattr(httpx, 'post', post)
    assert OllamaEmbeddings().encode(['example']) == [[1, 0]]


def test_gpu_memory_failure_falls_back_once_and_remembers_cpu(monkeypatch, caplog):
    monkeypatch.setenv('REPAIR_EMBEDDING_DEVICE', 'auto')
    calls = []
    def post(url, **kwargs):
        calls.append(kwargs['json'].get('options'))
        request = httpx.Request('POST', url)
        if len(calls) == 1:
            return httpx.Response(500, json={'error': 'CUDA error: out of memory'}, request=request)
        return httpx.Response(200, json={'embeddings': [[1, 0]]}, request=request)
    monkeypatch.setattr(httpx, 'post', post)
    encoder = OllamaEmbeddings()
    encoder.encode(['one'])
    encoder.encode(['two'])
    assert calls == [{'num_gpu': 999}, {'num_gpu': 0}, {'num_gpu': 0}]
    assert 'retrying on CPU' in caplog.text


def test_missing_model_is_not_hidden_by_cpu_fallback(monkeypatch):
    monkeypatch.setenv('REPAIR_EMBEDDING_DEVICE', 'auto')
    calls = []
    def post(url, **kwargs):
        calls.append(url)
        return httpx.Response(404, json={'error': 'model not found'}, request=httpx.Request('POST', url))
    monkeypatch.setattr(httpx, 'post', post)
    with pytest.raises(httpx.HTTPStatusError):
        OllamaEmbeddings().encode(['one'])
    assert len(calls) == 1
