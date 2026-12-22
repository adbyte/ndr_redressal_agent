from typing import Any

from pydantic import BaseModel, Field


class EvalStartRequest(BaseModel):
    awb: str = Field(min_length=1, max_length=100)
    tms_api_key: str = Field(min_length=1)


class CustomerMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class EvalMessageResponse(BaseModel):
    messages: list[dict[str, str]]


class ShipmentSummary(BaseModel):
    awb: str
    brand: str
    reason_code: str
    city: str
    status: str
    conversation_id: str | None = None
    conversation_status: str | None = None
    created_at: str


class TakeoverRequest(BaseModel):
    operator: str = Field(default="ops", max_length=100)


class OpsReplyRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    operator: str = Field(default="ops", max_length=100)


class ActionResult(BaseModel):
    action: str
    status: str
    details: dict[str, Any] = Field(default_factory=dict)
