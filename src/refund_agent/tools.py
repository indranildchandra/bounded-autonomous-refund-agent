"""The tool boundary. Every tool call goes through one wrapper that:

1. checks the principal holds the scope the tool needs (least privilege),
2. records the call, its raw upstream payload and its parsed output on the trace (audit),
3. validates the output against a Pydantic contract and fails closed on a mismatch,
4. for writes, derives an idempotency key so a retry can never act twice.

Write tools return a proposal for a person to approve, never an action.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from functools import wraps
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ValidationError

from . import store
from .contracts import Customer, Order, RefundProposal
from .identity import Principal
from .tracing import Tracer

M = TypeVar("M", bound=BaseModel)


class PermissionDenied(PermissionError):
    pass


class NotOrderOwner(PermissionDenied):
    pass


class ContractViolation(ValueError):
    def __init__(self, tool: str, error: ValidationError) -> None:
        self.tool, self.error = tool, error
        first = error.errors()[0]
        where = ".".join(str(p) for p in first["loc"]) or "(root)"
        super().__init__(f"{tool} output broke its contract at {where}: {first['msg']}")


@dataclass
class ToolContext:
    principal: Principal
    tracer: Tracer
    ledger: store.RefundLedger
    ticket_customer_id: str


def tool(name: str, *, scope: str, kind: Literal["read", "write"], output: type[M]) -> Callable:
    def decorate(fn: Callable[..., dict[str, Any]]) -> Callable[..., M]:
        @wraps(fn)
        def call(ctx: ToolContext, **kwargs: Any) -> M:
            with ctx.tracer.span(
                "tool", name, tool_kind=kind, scope=scope, args=kwargs,
                agent=ctx.principal.agent_id, on_behalf_of=ctx.principal.on_behalf_of,
            ) as span:
                if not ctx.principal.can(scope):
                    span.fail(f"principal lacks {scope}", status="denied")
                    raise PermissionDenied(f"{ctx.principal.agent_id} lacks {scope} for {name}")
                try:
                    raw = fn(ctx, **kwargs)
                except PermissionDenied as e:
                    span.fail(str(e), status="denied")
                    raise
                span.set(raw=raw)
                try:
                    parsed = output.model_validate(raw)
                except ValidationError as e:
                    violation = ContractViolation(name, e)
                    span.fail(str(violation), status="contract_violation")
                    raise violation from None
                span.set(output=parsed.model_dump(mode="json"))
                return parsed

        call.tool_name, call.scope, call.kind = name, scope, kind  # type: ignore[attr-defined]
        return call

    return decorate


@tool("get_order", scope="orders:read", kind="read", output=Order)
def get_order(ctx: ToolContext, *, order_id: str) -> dict[str, Any]:
    raw = store.get_order(order_id)
    # Row-level permission: the agent may only read orders of the customer on this ticket.
    if raw.get("customer_id") != ctx.ticket_customer_id:
        raise NotOrderOwner(f"order {order_id} does not belong to customer {ctx.ticket_customer_id}")
    return raw


@tool("get_customer", scope="customers:read", kind="read", output=Customer)
def get_customer(ctx: ToolContext, *, customer_id: str) -> dict[str, Any]:
    return store.get_customer(customer_id)


def idempotency_key(order_id: str, skus: list[str], amount: Decimal, reason: str) -> str:
    material = json.dumps([order_id, sorted(skus), f"{amount:.2f}", reason])
    return hashlib.sha256(material.encode()).hexdigest()[:16]


@tool("propose_refund", scope="refunds:propose", kind="write", output=RefundProposal)
def propose_refund(
    ctx: ToolContext, *, order_id: str, skus: list[str], amount: Decimal, reason: str,
    approver: Literal["support_agent", "team_lead"],
) -> dict[str, Any]:
    key = idempotency_key(order_id, skus, amount, reason)
    proposal, created = ctx.ledger.submit_proposal({
        "idempotency_key": key, "order_id": order_id, "skus": sorted(skus), "amount": str(amount),
        "currency": "INR", "reason": reason, "approver": approver,
        "proposed_by": ctx.principal.agent_id, "on_behalf_of": ctx.principal.on_behalf_of,
    })
    ctx.tracer.current().set(idempotency_key=key, duplicate=not created)
    return proposal


class RefundExecution(BaseModel):
    order_id: str
    amount: float
    by: str
    status: Literal["refunded"]


@tool("issue_refund", scope="refunds:execute", kind="write", output=RefundExecution)
def issue_refund(ctx: ToolContext, *, order_id: str, amount: Decimal) -> dict[str, Any]:
    """Moves money. Exists for humans in the approval UI; the agent's principal cannot call it."""
    return ctx.ledger.execute_refund(order_id, float(amount), by=ctx.principal.on_behalf_of)
