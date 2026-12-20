"""Slide 21: earn each stage with a number. The stage is a switch, not a rewrite.

    if stage is Stage.SHADOW:   return log_only(p)
    if stage is Stage.SUGGEST:  return show_to_rep(p)
    if stage is Stage.APPROVE or not in_slice(p): return queue_for_approval(p, stage)
    return execute(p, ledger)  # ACT_ALONE, and only inside the agreed slice

Same agent, same proposals at every stage; only where a proposal goes changes
(src/refund_agent/rollout.py). The slice here: damage claims up to Rs 1,000.
Run: python examples/rollout_stages.py   (--offline: no model)
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from _offline import chat_for

from refund_agent import agent, rollout
from refund_agent.contracts import Ticket
from refund_agent.ui import c, money, rule

TICKETS = [
    Ticket(ticket_id="RO-1", customer_id="C-1001", order_id="ORD-5001",
           message="The ceramic mug arrived shattered. The rest is fine."),
    Ticket(ticket_id="RO-2", customer_id="C-1009", order_id="ORD-5009", message="The phone case arrived cracked."),
    Ticket(ticket_id="RO-3", customer_id="C-1006", order_id="ORD-5006", message="The air fryer arrived damaged."),
]
COLORS = {"executed": "red", "queued_for_approval": "green", "shown_to_rep": "cyan", "logged": "grey"}


def main(argv: list[str] | None = None) -> int:
    chat = chat_for("--offline" in (argv if argv is not None else sys.argv[1:]))
    decisions = []
    for t in TICKETS:
        rt = agent.Runtime(chat=chat)
        decisions.append((t, *agent.handle(t, rt)[:1], rt))
    print(rule("one agent, four rollout stages"))
    print(f"  {'ticket':<10} {'proposal':<28}" + "".join(f"{s.value:<22}" for s in rollout.Stage))
    for t, d, rt in decisions:
        cells = []
        for stage in rollout.Stage:
            action = rollout.route_decision(d, rt.ledger, stage).action
            cells.append(c(f"{action:<22}", COLORS.get(action, "yellow")))
        proposal = f"{d.outcome} {money(d.amount)}" if d.amount else f"{d.outcome}"
        print(f"  {t.order_id:<10} {proposal:<28}" + "".join(cells))
    print(rule())
    print("  act_alone executes only inside the slice (damage up to Rs 1,000); everything else still queues")
    return 0


if __name__ == "__main__":
    sys.exit(main())
