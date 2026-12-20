"""Slide 13, agent-to-agent with contracts: reuse another agent's data access; add a hop and a contract.

    check = await billing_agent.call(
        RefundCheckV2(order_id=o.id))   # versioned

The billing agent already sits inside the payments data boundary. The refund side asks it a
question through a versioned contract; an old or malformed request fails loudly at the boundary
instead of being guessed at. Run: python examples/patterns/delegation.py   (no model needed)
"""

from __future__ import annotations

import sys
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(EXAMPLES), str(EXAMPLES.parent / "src")]

import asyncio  # noqa: E402
import time  # noqa: E402
from decimal import Decimal  # noqa: E402
from typing import Literal  # noqa: E402

from pydantic import BaseModel, ConfigDict, ValidationError  # noqa: E402

from refund_agent import store  # noqa: E402
from refund_agent.contracts import Order  # noqa: E402
from refund_agent.ui import c, money, rule  # noqa: E402


class RefundCheckV2(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    contract: Literal["refund-check/v2"] = "refund-check/v2"
    order_id: str


class RefundCheckResultV2(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    contract: Literal["refund-check-result/v2"] = "refund-check-result/v2"
    order_id: str
    paid_rupees: Decimal
    already_refunded: bool


class BillingAgent:
    """Owns payments data; answers only through its published, versioned contract."""

    hop_ms = 40

    async def call(self, request: dict | BaseModel) -> RefundCheckResultV2:
        raw = request.model_dump() if isinstance(request, BaseModel) else request
        check = RefundCheckV2.model_validate(raw)          # the contract is checked at the boundary
        await asyncio.sleep(self.hop_ms / 1000)            # every hop costs latency
        order = Order.model_validate(store.get_order(check.order_id))
        paid = sum((i.unit_price * i.qty for i in order.items), Decimal("0"))
        return RefundCheckResultV2(order_id=order.order_id, paid_rupees=paid,
                                   already_refunded=order.refund_status == "refunded")


async def demo() -> list[str]:
    billing_agent, lines = BillingAgent(), []
    started = time.perf_counter()
    check = await billing_agent.call(
        RefundCheckV2(order_id="ORD-5001"))   # versioned
    lines.append(f"v2 request      paid {money(check.paid_rupees)}, already refunded: {check.already_refunded} "
                 f"({(time.perf_counter() - started) * 1000:.0f} ms incl. the hop)")
    try:
        await billing_agent.call({"order": "ORD-5001", "version": 1})   # a caller still on v1
    except ValidationError as e:
        lines.append(f"v1 request      rejected at the boundary: {e.error_count()} contract errors")
    return lines


def main(argv: list[str] | None = None) -> int:
    print(rule("agent-to-agent, with contracts"))
    for line in asyncio.run(demo()):
        print(f"  {c(line, 'yellow') if 'rejected' in line else line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
