import base64
import binascii
import os
from functools import lru_cache

import functions_framework
from google.api_core.exceptions import AlreadyExists, Forbidden, GoogleAPICallError, RetryError, Unauthorized
from google.cloud import firestore
from pydantic import ValidationError

from common.events import FinancialEvent
from common.logs import log


@lru_cache
def database():
    return firestore.Client(project=os.environ["PROJECT_ID"],
                            database=os.environ["DATABASE_ID"])


@functions_framework.cloud_event
def process_event(cloud_event):
    try:
        if cloud_event["type"] != "google.cloud.pubsub.topic.v1.messagePublished":
            raise ValueError("Tipo CloudEvent invalido")
        raw = base64.b64decode(cloud_event.data["message"]["data"], validate=True)
        event = FinancialEvent.model_validate_json(raw)
    except (ValidationError, ValueError, KeyError, TypeError, binascii.Error):
        log(None, "INVALID", "funcion", "Evento permanente invalido; reconocido sin procesar")
        return  # ACK: no repetir eventos venenosos. No imprimir contenido invalido.

    try:
        document = database().collection("eventos").document(str(event.event_id))
        # Decimal se representa como texto exacto, sin redondeo binario.
        data = event.model_dump(mode="json")
        data["processed_at"] = firestore.SERVER_TIMESTAMP
        document.create(data, retry=None, timeout=10)
    except AlreadyExists:
        log(event.event_id, "DUPLICATE", "funcion", "Documento existente; sin nuevo procesamiento")
        return
    except (Forbidden, Unauthorized):
        log(event.event_id, "CONFIG_ERROR", "funcion", "Permisos incorrectos; revisar IAM")
        raise RuntimeError("Configuracion no disponible") from None
    except (GoogleAPICallError, RetryError, TimeoutError):
        log(event.event_id, "TEMPORARY_ERROR", "funcion", "Persistencia fallida; solicitar reentrega")
        raise RuntimeError("Persistencia no disponible") from None
    except Exception:
        log(event.event_id, "UNEXPECTED_ERROR", "funcion", "Fallo inesperado; solicitar reentrega")
        raise RuntimeError("Fallo de procesamiento") from None
    log(event.event_id, "CREATED", "funcion", "Documento creado atomicamente")
