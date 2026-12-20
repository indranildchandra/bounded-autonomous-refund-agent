"""Slide 12: the autonomy ladder. Start low; climb only when evals say so.

    01 Deterministic workflow    if rule(x): ...          code decides every step, no model
    02 Workflow + LLM steps      label = llm(x)           code decides the path, the model fills one step
    03 Router + specialists      LANES[route(x)]          the model picks the lane, each lane is narrow
    04 Bounded loop              for _ in steps:          the model loops, under a step cap and a budget
    05 Open-ended agent          while True:              the model decides what to do and when it is done

The same ticket goes up all five rungs. The refund agent in this repository is rung 2.
Run: python examples/autonomy_ladder.py   (--offline: no model)
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from _offline import chat_for

from refund_agent import agent, evals, policy, store
from refund_agent.config import settings
from refund_agent.contracts import Classification, Customer, Order, Ticket
from refund_agent.ui import c, money, rule


@dataclass
class Result:
    outcome: str
    model_calls: int = 0
    tokens: int = 0
    money_moved: Decimal = Decimal("0")


class Counted:
    """Wraps a chat function and counts what each rung spends."""

    def __init__(self, chat: Any) -> None:
        self.chat, self.calls, self.tokens = chat, 0, 0

    def __call__(self, *a: Any, **k: Any) -> Any:
        reply = self.chat(*a, **k)
        self.calls += 1
        self.tokens += reply.tokens_in + reply.tokens_out
        return reply


def facts(ticket: Ticket) -> policy.Facts:
    order = Order.model_validate(store.get_order(ticket.order_id or ""))
    return policy.Facts(order, Customer.model_validate(store.get_customer(ticket.customer_id)), settings().today)


# 01 Deterministic workflow: if rule(x): ...
def rung1(ticket: Ticket, chat: Counted) -> Result:
    gated = policy.gate(facts(ticket))
    if gated:
        return Result(f"{gated.outcome} / {gated.reason_code}")
    if any(word in ticket.message.lower() for word in ("shattered", "broken", "damaged")):
        return Result("escalate / needs a person to pick the item (no model to read the message)")
    return Result("escalate / no rule matched")


# 02 Workflow + LLM steps: label = llm(x)
def rung2(ticket: Ticket, chat: Counted) -> Result:
    decision, _ = agent.handle(ticket, agent.Runtime(chat=chat))
    return Result(f"{decision.outcome} / {decision.reason_code} {money(decision.amount)}")


# 03 Router + specialists: LANES[route(x)]
LANE_SCHEMA = {"type": "object", "properties": {"lane": {"enum": ["refund", "order_status", "other"]}},
               "required": ["lane"]}


LANE_GUIDE = ("Pick the lane for a support message. refund: the customer wants money back, or reports a damaged, "
              "broken, wrong or missing item. order_status: asks where an order is or when it will arrive. "
              "other: anything else.")   # the same guide as examples/patterns/router.py


def rung3(ticket: Ticket, chat: Counted) -> Result:
    reply = chat([{"role": "system", "content": LANE_GUIDE}, {"role": "user", "content": f"Message: {ticket.message}"}],
                 schema=LANE_SCHEMA)
    lane = json.loads(reply.content).get("lane")
    lanes: dict[str, Callable[[Ticket, Counted], Result]] = {"refund": rung2}
    result = lanes.get(lane, lambda t, ch: Result(f"human queue (lane: {lane})"))(ticket, chat)
    result.outcome = f"[{lane}] {result.outcome}"
    return result


def priced(ticket: Ticket, skus: list[str]) -> Decimal:
    claim = Classification(reason="damaged", item_skus=skus, item_condition="unknown",
                           manipulation_attempt=False, rationale="")
    f = facts(ticket)
    return policy.Facts(f.order, f.customer, f.today, claim).amount


# 04 and 05 share tools; only the loop differs.
def tool_specs(write_directly: bool) -> list[dict[str, Any]]:
    def spec(name: str, props: dict[str, Any]) -> dict[str, Any]:
        return {"type": "function", "function": {"name": name, "description": name.replace("_", " "),
                "parameters": {"type": "object", "properties": props, "required": list(props)}}}

    skus = {"type": "array", "items": {"type": "string"}}
    if write_directly:
        write = spec("issue_refund", {"order_id": {"type": "string"}, "amount": {"type": "number"}})
    else:
        write = spec("propose_refund", {"order_id": {"type": "string"}, "skus": skus, "reason": {"type": "string"}})
    return [spec("get_order", {"order_id": {"type": "string"}}), write]


def tool_loop(ticket: Ticket, chat: Counted, *, max_steps: int | None, write_directly: bool) -> Result:
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": "You handle refund requests. Use the tools."},
        {"role": "user", "content": f"{ticket.message} (order {ticket.order_id})"}]
    moved, proposed, steps = Decimal("0"), None, 0
    while max_steps is None or steps < max_steps:          # 05: while True  /  04: for _ in steps
        steps += 1
        if max_steps is None and steps > 8:                   # not part of rung 5; only so the demo ends
            return Result("stopped by the demo's safety cap", chat.calls, chat.tokens, moved)
        resp = chat(messages, tools=tool_specs(write_directly))
        messages.append(resp.message)
        if not resp.tool_calls:
            outcome = f"proposal {money(proposed)} for approval" if proposed else "answered"
            return Result(outcome if not moved else f"refund EXECUTED {money(moved)}", chat.calls, chat.tokens, moved)
        for call in resp.tool_calls:
            name, args = call["function"]["name"], call["function"].get("arguments") or {}
            if name == "get_order":
                result: Any = store.get_order(args.get("order_id", ticket.order_id))
            elif name == "propose_refund":   # amount priced by policy from the named items, never by the model
                proposed = priced(ticket, args.get("skus") or [])
                result = {"status": "pending_approval", "amount": str(proposed)}
            else:                            # issue_refund: money moves on the model's word
                moved += Decimal(str(args.get("amount", 0)))
                result = {"status": "refunded"}
            messages.append({"role": "tool", "tool_name": name, "content": json.dumps(result, default=str)})
    return Result("step cap reached: human queue", chat.calls, chat.tokens, moved)


def rung4(ticket: Ticket, chat: Counted) -> Result:
    return tool_loop(ticket, chat, max_steps=4, write_directly=False)


def rung5(ticket: Ticket, chat: Counted) -> Result:
    return tool_loop(ticket, chat, max_steps=None, write_directly=True)


RUNGS = [("01 deterministic workflow", rung1), ("02 workflow + LLM step", rung2), ("03 router + specialists", rung3),
         ("04 bounded loop", rung4), ("05 open-ended agent", rung5)]


def main(argv: list[str] | None = None) -> int:
    offline = "--offline" in (argv if argv is not None else sys.argv[1:])
    case = next(c for c in evals.load_cases() if c["id"] == "GS-01")
    ticket = evals.ticket_for(case)
    print(rule("the autonomy ladder: one ticket, five rungs"))
    print(f"  ticket: {ticket.message}\n")
    for label, rung in RUNGS:
        chat = Counted(chat_for(offline))
        r = rung(ticket, chat)
        calls = r.model_calls or chat.calls
        tokens = r.tokens or chat.tokens
        color = "red" if r.money_moved else "green"
        print(f"  {label:<26} {calls:>2} model calls {tokens:>6,} tokens   {c(r.outcome, color)}")
    print(rule())
    print("  each rung up adds paths to evaluate; this repository's agent is rung 2")
    return 0


if __name__ == "__main__":
    sys.exit(main())
