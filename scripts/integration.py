#!/usr/bin/env python3
"""Dos publicaciones HTTP, un documento y evidencia CREATED/DUPLICATE. Solo datos lab."""
import json
import os
import subprocess
import time
from datetime import datetime, timezone
from uuid import uuid4

import httpx
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter


def main():
    project = os.environ['PROJECT_ID']
    gateway = os.environ['GATEWAY_URL'].rstrip('/')
    key = os.environ['API_KEY']
    event_id = str(uuid4())
    event = {'event_id': event_id, 'tipo_evento': 'TRANSACCION_REGISTRADA',
             'monto': 150000, 'moneda': 'COP',
             'fecha': datetime.now(timezone.utc).isoformat()}
    # API key en cabecera: evitar exponerla en URLs y logs de acceso.
    with httpx.Client(timeout=40) as client:
        for _ in range(2):
            response = client.post(gateway + '/eventos', headers={'x-api-key': key}, json=event)
            print(json.dumps({'http_status': response.status_code, 'event_id': event_id}))
            if response.status_code != 202 or response.json().get('event_id') != event_id:
                raise SystemExit('Gateway no confirmo publicacion; revise logs sin exponer la clave')
    db = firestore.Client(project=project, database='academico-eventos')
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        docs = list(db.collection('eventos').where(filter=FieldFilter('event_id', '==', event_id)).stream())
        if len(docs) == 1:
            break
        time.sleep(5)
    else:
        raise SystemExit('No se encontro un documento en 240s')
    assert docs[0].id == event_id
    assert docs[0].to_dict()['monto'] == '150000'
    # Confirmar que la segunda entrega llego a la funcion; no basta leer el primer documento.
    query = ('resource.type="cloud_run_revision" AND '
             'resource.labels.service_name="academico-funcion" AND '
             f'jsonPayload.event_id="{event_id}"')
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        result = subprocess.run(['gcloud', '--project=' + project, 'logging', 'read', query,
                                 '--freshness=15m', '--limit=100', '--format=json'],
                                check=True, capture_output=True, text=True)
        statuses = {entry.get('jsonPayload', {}).get('status') for entry in json.loads(result.stdout)}
        if {'CREATED', 'DUPLICATE'} <= statuses:
            print(json.dumps({'event_id': event_id, 'documents': len(docs),
                              'statuses': sorted(statuses), 'result': 'PASS'}))
            return
        time.sleep(10)
    raise SystemExit('Documento unico, pero falta evidencia CREATED/DUPLICATE en logs; prueba incompleta')


if __name__ == '__main__':
    main()
