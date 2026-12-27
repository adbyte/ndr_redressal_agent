"""Resolve and persist settings for the exact brand received from the TMS."""

import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import BrandPolicy, settings
from app.models import IntegrationState

PREFIX = "brand-policy:"


def _key(brand: str) -> str:
    return PREFIX + hashlib.sha256(brand.encode()).hexdigest()


def effective(db: Session, brand: str) -> BrandPolicy:
    row = db.get(IntegrationState, _key(brand))
    if row is not None:
        return BrandPolicy.model_validate(row.detail["policy"])
    return settings.brand_policies.get(brand) or BrandPolicy()


def list_overrides(db: Session) -> dict[str, dict[str, Any]]:
    policies = {
        brand: {"policy": policy.model_dump(mode="json"), "source": "environment"}
        for brand, policy in settings.brand_policies.items()
    }
    for row in db.scalars(select(IntegrationState).where(IntegrationState.name.startswith(PREFIX))):
        policies[row.detail["brand"]] = {"policy": row.detail["policy"], "source": "saved"}
    return policies


def save(db: Session, brand: str, policy: BrandPolicy) -> None:
    key = _key(brand)
    row = db.get(IntegrationState, key)
    if row is None:
        row = IntegrationState(name=key, status="configured")
        db.add(row)
    row.detail = {"brand": brand, "policy": policy.model_dump(mode="json")}
    db.commit()


def reset(db: Session, brand: str) -> None:
    row = db.get(IntegrationState, _key(brand))
    if row is not None:
        db.delete(row)
        db.commit()
