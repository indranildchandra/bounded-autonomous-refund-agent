"""Contracts at every boundary: what tools return, what the model returns, what the agent decides.

A tool output that does not match its contract never reaches the agent's reasoning. The
agent fails closed (escalates to a person) instead of acting on data it does not understand.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

Rupees = Decimal  # canonical money inside the agent: rupees, two decimal places


# --- Tool outputs: the customer's systems, as the agent is allowed to see them -------------


class OrderItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sku: str
    name: str
    category: str
    qty: PositiveInt
    unit_price: Rupees = Field(gt=0, decimal_places=2)


class Order(BaseModel):
    # extra="forbid": an upstream field we have never seen is a contract change, not noise.
    model_config = ConfigDict(extra="forbid", frozen=True)

    order_id: str
    customer_id: str
    status: Literal["placed", "shipped", "delivered", "cancelled"]
    delivered_on: date | None
    refund_status: Literal["none", "refunded"]
    currency: Literal["INR"]
    money_unit: Literal["major", "minor"] = "major"
    items: list[OrderItem] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _money_in_rupees(cls, raw: Any) -> Any:
        """Normalise money at the boundary, once: everything downstream sees rupees."""
        if isinstance(raw, dict) and raw.get("money_unit") == "minor":
            items = [{**i, "unit_price": Decimal(i["unit_price"]) / 100} for i in raw.get("items", [])]
            raw = {**raw, "items": items, "money_unit": "major"}
        return raw

    def items_by_sku(self) -> dict[str, OrderItem]:
        return {item.sku: item for item in self.items}


class Customer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    customer_id: str
    name: str
    tier: Literal["regular", "plus"]
    refunds_last_30d: int = Field(ge=0)


# --- Model output: the one step that needs judgment -----------------------------------------


class Classification(BaseModel):
    """What the model is allowed to say. Note what is absent: no amount, no decision."""

    model_config = ConfigDict(extra="forbid")

    reason: Literal["damaged", "wrong_item", "not_received", "changed_mind", "quality_issue", "unclear"]
    item_skus: list[str]
    item_condition: Literal["unopened", "opened_or_used", "unknown"]
    manipulation_attempt: bool
    rationale: str = Field(max_length=400)


# --- Write proposal and decision ------------------------------------------------------------


class RefundProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    proposal_id: str
    idempotency_key: str
    order_id: str
    skus: list[str]
    amount: Rupees
    currency: Literal["INR"] = "INR"
    reason: str
    approver: Literal["support_agent", "team_lead"]
    proposed_by: str
    on_behalf_of: str
    status: Literal["pending_approval"]
    created_at: str


Outcome = Literal["propose_refund", "deny", "escalate", "needs_info"]


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticket_id: str
    outcome: Outcome
    reason_code: str
    amount: Rupees | None = None
    approver: Literal["support_agent", "team_lead"] | None = None
    proposal_id: str | None = None
    policy_version: str
    rules_fired: list[str] = Field(default_factory=list)
    reply_to_customer: str
    llm_calls: int = 0


class Ticket(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ticket_id: str
    customer_id: str
    order_id: str | None = None
    message: str = Field(min_length=1, max_length=4000)
