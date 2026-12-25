"""Local fixture for the order lifecycle in the stage-0 implementation plan."""

import os
import secrets
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

TOKEN_ENV = "JAYTESTPILOT_ORDER_TOKEN"
OrderStatus = Literal["PENDING", "CANCELLED", "PAID"]


class CreateOrder(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    sku: str = Field(min_length=1, max_length=32)
    quantity: int = Field(ge=1, le=10)


class Order(CreateOrder):
    model_config = ConfigDict(frozen=True)

    id: UUID
    status: OrderStatus


class Payment(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    order_id: UUID
    status: Literal["SUCCEEDED"]


class ErrorResponse(BaseModel):
    detail: str


bearer = HTTPBearer(auto_error=False, scheme_name="OrderDemoBearer")


def require_token(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> None:
    expected = os.environ.get(TOKEN_ENV)
    if not expected or credentials is None or not secrets.compare_digest(credentials.credentials.encode(), expected.encode()):
        raise HTTPException(401, "bearer_required", headers={"WWW-Authenticate": "Bearer"})


unauthorized = {401: {"model": ErrorResponse, "description": "Missing or invalid bearer"}}
not_found = {404: {"model": ErrorResponse, "description": "Order not found"}}
conflict = {409: {"model": ErrorResponse, "description": "Operation rejected by the order state"}}
router = APIRouter(prefix="/orders", dependencies=[Depends(require_token)], responses=unauthorized)
orders: dict[UUID, Order] = {}
payments: dict[UUID, tuple[str, Payment]] = {}
lock = Lock()


def lookup(order_id: UUID) -> Order:
    if order_id not in orders:
        raise HTTPException(404, "order_not_found")
    return orders[order_id]


@router.post("", status_code=201, operation_id="create_order")
def create_order(request: CreateOrder) -> Order:
    order = Order(id=uuid4(), status="PENDING", **request.model_dump())
    with lock:
        orders[order.id] = order
    return order


@router.get("/{orderId}", operation_id="get_order", responses=not_found)
def get_order(orderId: UUID) -> Order:
    with lock:
        return lookup(orderId)


@router.post("/{orderId}/cancel", operation_id="cancel_order", responses=not_found | conflict)
def cancel_order(orderId: UUID) -> Order:
    with lock:
        order = lookup(orderId)
        if order.status == "PAID":
            raise HTTPException(409, "order_already_paid")
        orders[orderId] = order.model_copy(update={"status": "CANCELLED"})
        return orders[orderId]


@router.post("/{orderId}/pay", operation_id="pay_order", responses=not_found | conflict)
def pay_order(
    orderId: UUID, idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]
) -> Payment:
    with lock:
        order = lookup(orderId)
        if order.status == "CANCELLED":
            raise HTTPException(409, "order_cancelled")
        previous = payments.get(orderId)
        if previous is not None:
            if previous[0] == idempotency_key:
                return previous[1]
            raise HTTPException(409, "order_already_paid")
        payment = Payment(id=uuid4(), order_id=orderId, status="SUCCEEDED")
        payments[orderId] = (idempotency_key, payment)
        orders[orderId] = order.model_copy(update={"status": "PAID"})
        return payment


@router.get("/{orderId}/payments", operation_id="get_payments", responses=not_found)
def get_payments(orderId: UUID) -> list[Payment]:
    with lock:
        lookup(orderId)
        return [payments[orderId][1]] if orderId in payments else []


app = FastAPI(title="JayTestPilot Order Demo", version="0.1.0", docs_url=None, redoc_url=None)
app.include_router(router)
