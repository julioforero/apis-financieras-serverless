import json
import re


def log(event_id, status, componente, mensaje):
    # Nunca imprimir payload, excepciones, tokens ni valores de entrada sin validar.
    safe_id = str(event_id) if event_id is not None else None
    if safe_id and not re.fullmatch(r"[0-9a-fA-F-]{36}", safe_id):
        safe_id = None
    print(json.dumps({"event_id": safe_id, "status": status,
                      "componente": componente, "mensaje": mensaje}), flush=True)
