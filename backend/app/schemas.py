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
    operator: str = Field(default="ops", min_length=1, max_length=100)
    reason: str = Field(default="operator takeover", min_length=1, max_length=500)


class ReleaseRequest(BaseModel):
    operator: str = Field(default="ops", min_length=1, max_length=100)
    reason: str = Field(default="released to automation", min_length=1, max_length=500)


class OpsReplyRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    operator: str = Field(default="ops", min_length=1, max_length=100)


class ConversationMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    operator: str | None = Field(default=None, max_length=100)
    as_operator: bool = False


class DemoNdrRequest(BaseModel):
    reason_code: str = Field(default="CUSTOMER_NOT_REACHABLE", max_length=80)
    language: str = Field(default="en", max_length=20)
    customer_name: str = Field(default="Demo Customer", max_length=100)


class DemoRunRequest(BaseModel):
    scenario_id: str = Field(min_length=1, max_length=80)


class ActionResult(BaseModel):
    action: str
    status: str
    details: dict[str, Any] = Field(default_factory=dict)
