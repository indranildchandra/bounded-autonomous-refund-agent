"""Slide 31: assume it will go wrong; decide now what happens.

    @guarded(max_steps=8, max_cost_usd=0.01, timeout_s=60, fallback=human_queue)
    def run_refund_agent(ticket: Ticket, budget: Budget) -> Decision: ...      (src/refund_agent/agent.py)

    if flags.on(flags.KILL_WRITES):
        return human_queue(p, stage, "kill_writes flag is on")                  (src/refund_agent/rollout.py)

Every limit ends in the same deterministic fallback: a person gets the ticket, with the reason.
Run: python examples/limits_and_kill_switch.py   (--offline: no model)
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from _offline import OfflineModel

from refund_agent import agent, evals, rollout
from refund_agent.contracts import Decision, Ticket
from refund_agent.guardrails import Budget, guarded
from refund_agent.ui import c, money, rule


@guarded(max_steps=8, max_cost_usd=0.01, timeout_s=0.5, fallback=agent.human_queue)
def slow_run(ticket: Ticket, budget: Budget) -> Decision:
    time.sleep(2)   # a provider that hangs
    return agent.handle(ticket)[0]


def show(label: str, d: Decision) -> None:
    color = "green" if d.outcome == "propose_refund" else "yellow"
    print(f"  {label:<34} {c(d.outcome + ' / ' + d.reason_code, color)} {money(d.amount) if d.amount else ''}")


@contextmanager
def env(**values: str) -> Iterator[None]:
    """Set environment variables for a block, then put back exactly what was there."""
    old = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def main(argv: list[str] | None = None) -> int:
    if "--offline" in (argv if argv is not None else sys.argv[1:]):
        agent.llm_module.chat = OfflineModel()   # type: ignore[assignment]
    ticket = evals.ticket_for(next(x for x in evals.load_cases() if x["id"] == "GS-01"))
    print(rule("limits, a kill switch for writes, a person as the fallback"))
    show("run_refund_agent", agent.run_refund_agent(ticket))
    show("provider hangs past timeout_s", slow_run(ticket))

    with env(AGENT_KILL_SWITCH="1"):
        show("kill switch on", agent.run_refund_agent(ticket))

    rt = agent.Runtime()
    decision = agent.handle(ticket, rt)[0]
    with env(AGENT_FLAGS="refund_agent.kill_writes"):
        routed = rollout.route_decision(decision, rt.ledger, rollout.Stage.ACT_ALONE)
    print(f"  {'kill_writes flag, stage act_alone':<34} {c(routed.action + ': ' + routed.note, 'yellow')} "
          f"(executed refunds: {len(rt.ledger.executed)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
