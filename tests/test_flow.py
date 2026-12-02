import base64
import importlib.util
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from unittest.mock import Mock

import pytest
from cloudevents.http import CloudEvent
from fastapi.testclient import TestClient
from google.api_core.exceptions import AlreadyExists, ServiceUnavailable
from pydantic import ValidationError

from common.events import FinancialEvent
from services.api import main as api

spec = importlib.util.spec_from_file_location('financial_function', Path('services/function/main.py'))
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)
EVENT = {'event_id': '11111111-1111-4111-8111-111111111111',
         'tipo_evento': 'TRANSACCION_REGISTRADA', 'monto': 150000,
         'moneda': 'COP', 'fecha': '2026-12-01T10:00:00-05:00'}


def envelope(payload):
    return CloudEvent({'specversion': '1.0', 'id': 'lab-message',
                       'source': '//pubsub.googleapis.com/projects/lab/topics/lab',
                       'type': 'google.cloud.pubsub.topic.v1.messagePublished'},
                      {'message': {'data': base64.b64encode(json.dumps(payload).encode()).decode()}})


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv('PROJECT_ID', 'lab-only')
    monkeypatch.setenv('TOPIC_ID', 'academico-eventos-financieros')
    return TestClient(api.app)


@pytest.fixture
def db(monkeypatch):
    fake = Mock()
    monkeypatch.setattr(worker, 'database', lambda: fake)
    return fake


def test_valid_event():
    assert FinancialEvent.model_validate(EVENT).monto == 150000


@pytest.mark.parametrize('change', [
    {'monto': 0}, {'monto': -1}, {'monto': 'NaN'}, {'monto': 'Infinity'},
    {'monto': 1.001}, {'moneda': 'XXX'}, {'event_id': '../unsafe'},
    {'fecha': '2026-01-01'}, {'fecha': '2026-01-01T10:00:00'},
    {'tipo_evento': 'OTRO'}, {'cuenta': 'dato-no-permitido'},
])
def test_invalid_event(change):
    with pytest.raises(ValidationError):
        FinancialEvent.model_validate(EVENT | change)


def test_health(client):
    assert client.get('/health').json() == {'status': 'ok'}


def test_publication_confirmed(client, monkeypatch):
    publisher = Mock()
    publisher.topic_path.return_value = 'projects/lab-only/topics/academico-eventos-financieros'
    publisher.publish.return_value.result.return_value = 'message-1'
    monkeypatch.setattr(api, 'publisher', lambda: publisher)
    response = client.post('/eventos', json=EVENT)
    assert response.status_code == 202
    assert response.json() == {'event_id': EVENT['event_id']}
    publisher.publish.return_value.result.assert_called_once_with(timeout=15)
    args, kwargs = publisher.publish.call_args
    assert json.loads(args[1])['monto'] == '150000'
    assert kwargs == {'event_id': EVENT['event_id']}


def test_api_rejects_without_publishing(client, monkeypatch):
    publisher = Mock()
    monkeypatch.setattr(api, 'publisher', publisher)
    response = client.post('/eventos', json=EVENT | {'monto': -1})
    assert response.status_code == 422
    publisher.assert_not_called()
    assert response.json() == {'detail': 'Evento invalido'}


def test_publish_timeout(client, monkeypatch):
    publisher = Mock()
    publisher.publish.return_value.result.side_effect = TimeoutError('secret')
    monkeypatch.setattr(api, 'publisher', lambda: publisher)
    response = client.post('/eventos', json=EVENT)
    assert response.status_code == 503
    assert 'secret' not in response.text


def test_persistence(db, capsys):
    worker.process_event(envelope(EVENT))
    db.collection.assert_called_once_with('eventos')
    db.collection.return_value.document.assert_called_once_with(EVENT['event_id'])
    doc = db.collection.return_value.document.return_value
    args, kwargs = doc.create.call_args
    assert args[0]['monto'] == '150000'
    assert kwargs == {'retry': None, 'timeout': 10}
    doc.get.assert_not_called()
    doc.set.assert_not_called()
    assert json.loads(capsys.readouterr().out)['status'] == 'CREATED'


def test_duplicate(db, capsys):
    db.collection.return_value.document.return_value.create.side_effect = AlreadyExists('exists')
    worker.process_event(envelope(EVENT))
    assert json.loads(capsys.readouterr().out)['status'] == 'DUPLICATE'


def test_permanent_invalid_ack(db, capsys):
    worker.process_event(envelope(EVENT | {'moneda': 'INVALID'}))
    db.collection.assert_not_called()
    assert json.loads(capsys.readouterr().out)['status'] == 'INVALID'


@pytest.mark.parametrize('error', [ServiceUnavailable('secret'), TimeoutError('secret')])
def test_temporary_failure_requests_retry(db, capsys, error):
    db.collection.return_value.document.return_value.create.side_effect = error
    with pytest.raises(RuntimeError, match='Persistencia no disponible'):
        worker.process_event(envelope(EVENT))
    output = capsys.readouterr().out
    assert json.loads(output)['status'] == 'TEMPORARY_ERROR'
    assert 'secret' not in output


def test_bad_base64_ack(db):
    event = envelope(EVENT)
    event.data['message']['data'] = '!!!!'
    worker.process_event(event)
    db.collection.assert_not_called()


def test_concurrent_deliveries_one_create(db, capsys):
    lock, records = Lock(), {}

    def atomic_create(data, **kwargs):
        with lock:
            if data['event_id'] in records:
                raise AlreadyExists('exists')
            records[data['event_id']] = data

    db.collection.return_value.document.return_value.create.side_effect = atomic_create
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: worker.process_event(envelope(EVENT)), range(16)))
    statuses = [json.loads(line)['status'] for line in capsys.readouterr().out.splitlines()]
    assert len(records) == 1
    assert statuses.count('CREATED') == 1
    assert statuses.count('DUPLICATE') == 15
