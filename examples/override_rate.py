"""Slide 29: the override rate is one query (sql/override_rate.sql).

At the suggest stage every proposal is shown to a rep, who accepts it or changes it. Stored next
to the proposal, that choice becomes the most honest quality signal there is. This example
runs the agent at the suggest stage on a few days of tickets, records what a rep approved, and
runs the exact query from the slide on SQLite. Run: python examples/override_rate.py   (--offline: no model)
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from _offline import chat_for

from refund_agent import agent, rollout
from refund_agent.config import ROOT
from refund_agent.contracts import RefundProposal, Ticket
from refund_agent.ui import c, rule

# (customer, order, message, what the rep approved as a fraction of the proposal)
DAYS = [
    [("C-1001", "ORD-5001", "The ceramic mug arrived shattered.", 1.0),
     ("C-1009", "ORD-5009", "The phone case arrived cracked.", 1.0)],
    [("C-1001", "ORD-5001", "My mug was broken in the box.", 1.0),
     ("C-1010", "ORD-5010", "The bedsheet set arrived torn and damaged.", 0.5)],
    [("C-1009", "ORD-5009", "Phone case is damaged.", 1.0),
     ("C-1001", "ORD-5001", "Mug cracked on arrival, coasters scratched too.", 0.6)],
]


def paise(rupees: Decimal) -> int:
    return int(rupees * 100)   # the unit is in the column name: refund_proposals.*_paise


def connect() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.create_function("date_trunc", 2, lambda unit, ts: ts[:10])   # Postgres' date_trunc('day', ...) on SQLite
    db.executescript((ROOT / "sql" / "schema.sql").read_text())
    return db


def main(argv: list[str] | None = None) -> int:
    chat = chat_for("--offline" in (argv if argv is not None else sys.argv[1:]))
    db, start = connect(), datetime(2026, 12, 1, 10, 0)
    print(rule("the override rate, at the suggest stage"))
    for day, tickets in enumerate(DAYS):
        for n, (customer, order, message, approved) in enumerate(tickets):
            rt = agent.Runtime(chat=chat)
            decision, _ = agent.handle(Ticket(ticket_id=f"OV-{day}-{n}", customer_id=customer, order_id=order,
                                              message=message), rt)
            routed = rollout.route_decision(decision, rt.ledger, rollout.Stage.SUGGEST)
            if routed.action != "shown_to_rep":
                continue
            p = RefundProposal.model_validate(next(iter(rt.ledger.proposals.values())))
            final = paise(p.amount * Decimal(str(approved)))
            db.execute("INSERT INTO refund_proposals VALUES (?,?,?,?,?,?,?,?)",
                       (f"{p.proposal_id}-{day}{n}", p.order_id, p.reason, p.approver, routed.stage.value,
                        paise(p.amount), final, (start + timedelta(days=day, minutes=n)).isoformat(" ")))
            edited = c("edited", "yellow") if final != paise(p.amount) else "accepted"
            print(f"  day {day + 1}  {p.order_id}  proposed Rs {p.amount:,.2f}  rep {edited}")
    print(rule("sql/override_rate.sql"))
    for day, rate in db.execute((ROOT / "sql" / "override_rate.sql").read_text()):
        print(f"  {day}  override rate {rate:.0%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
