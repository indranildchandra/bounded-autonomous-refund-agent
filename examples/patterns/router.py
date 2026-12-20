"""Slide 13, router + specialists: cheap and fast; a misroute fails silently, so keep a human lane.

    lane = classify(msg, LANES)
    return LANES.get(lane, to_human)(ticket)

A small model picks the lane from a fixed list; each lane is narrow code. Anything it cannot
place goes to a person. Run: python examples/patterns/router.py   (--offline: no model)
"""

from __future__ import annotations

import sys
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(EXAMPLES), str(EXAMPLES.parent / "src")]

import json  # noqa: E402
from collections.abc import Callable  # noqa: E402
from typing import Any  # noqa: E402

from _offline import chat_for  # noqa: E402

from refund_agent import agent, store  # noqa: E402
from refund_agent.contracts import Ticket  # noqa: E402
from refund_agent.ui import c, money, rule  # noqa: E402


def refund_lane(t: Ticket, chat: Any) -> str:
    d, _ = agent.handle(t, agent.Runtime(chat=chat))
    return f"refund agent: {d.outcome} / {d.reason_code} {money(d.amount) if d.amount else ''}".rstrip()


def status_lane(t: Ticket, chat: Any) -> str:
    order = store.get_order(t.order_id or "")
    return f"status lookup: {order['order_id']} is {order['status']} (no model needed)"


def to_human(t: Ticket, chat: Any) -> str:
    return "human queue: outside every lane"


LANES: dict[str, Callable[[Ticket, Any], str]] = {"refund": refund_lane, "order_status": status_lane}
SCHEMA = {"type": "object", "properties": {"lane": {"enum": [*LANES, "other"]}}, "required": ["lane"]}


LANE_GUIDE = ("Pick the lane for a support message. refund: the customer wants money back, or reports a damaged, "
              "broken, wrong or missing item. order_status: asks where an order is or when it will arrive. "
              "other: anything else.")


def classify(msg: str, lanes: dict[str, Any], chat: Any) -> str:
    messages = [{"role": "system", "content": LANE_GUIDE}, {"role": "user", "content": f"Message: {msg}"}]
    return json.loads(chat(messages, schema=SCHEMA).content).get("lane", "other")


def handle(t: Ticket, chat: Any) -> tuple[str, str]:
    lane = classify(t.message, LANES, chat)
    return lane, LANES.get(lane, to_human)(t, chat)


MESSAGES = [
    ("C-1001", "ORD-5001", "The ceramic mug arrived shattered. Refund please."),
    ("C-1004", "ORD-5004", "Where is my order? When will the headphones arrive?"),
    ("C-1010", "ORD-5010", "Can you recommend a good pillow to go with the bedsheets?"),
]


def main(argv: list[str] | None = None) -> int:
    chat = chat_for("--offline" in (argv if argv is not None else sys.argv[1:]))
    print(rule("router + specialists"))
    for i, (customer, order, msg) in enumerate(MESSAGES):
        lane, result = handle(Ticket(ticket_id=f"RT-{i}", customer_id=customer, order_id=order, message=msg), chat)
        print(f"  {c(lane, 'cyan'):<24} {msg}\n{'':<17}-> {result}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
