from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class FinancialEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    tipo_evento: Literal["TRANSACCION_REGISTRADA"]
    monto: Decimal = Field(gt=0, le=Decimal("999999999999.99"), max_digits=14, decimal_places=2)
    moneda: Literal["COP", "USD", "EUR"]
    fecha: AwareDatetime
