import os
from functools import lru_cache

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from google.cloud import pubsub_v1

from common.events import FinancialEvent
from common.logs import log

app = FastAPI(title="Eventos financieros de laboratorio", docs_url=None, redoc_url=None)


@lru_cache
def publisher():
    return pubsub_v1.PublisherClient()


@app.exception_handler(RequestValidationError)
async def invalid_event(request: Request, exc: RequestValidationError):
    log(None, "INVALID", "api", "Solicitud rechazada por validacion")
    return JSONResponse(status_code=422, content={"detail": "Evento invalido"})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/eventos", status_code=202)
def register(event: FinancialEvent):
    try:
        client = publisher()
        topic = client.topic_path(os.environ["PROJECT_ID"], os.environ["TOPIC_ID"])
        result = client.publish(topic, event.model_dump_json().encode("utf-8"),
                                event_id=str(event.event_id))
        result.result(timeout=15)  # Confirmacion del servidor, no solo cola local.
    except Exception:
        log(event.event_id, "TEMPORARY_ERROR", "api", "Publicacion no confirmada")
        raise HTTPException(status_code=503, detail="Reintente con el mismo event_id") from None
    log(event.event_id, "PUBLISHED", "api", "Pub/Sub confirmo la publicacion")
    return {"event_id": str(event.event_id)}
