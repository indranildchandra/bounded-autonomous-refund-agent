"""Staged rollout: the stage is a switch, not a rewrite.

The agent and its proposals are the same at every stage; only where a proposal goes changes.

    shadow     runs on live requests, logged, never shown        measure: agreement with the human
    suggest    shown to the rep, who decides                     measure: acceptance and override rate
    approve    queued; one click executes (the default)          measure: rejects, time to approve
    act_alone  executes, but only inside the agreed slice        measure: reversals, escalations

Configure with ROLLOUT_STAGE, ROLLOUT_SLICE_REASONS and ROLLOUT_SLICE_MAX_RUPEES. The
refund_agent.kill_writes flag (flags.py) sends every write to a person at any stage.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

from . import flags, store
from .config import settings
from .contracts import Decision, RefundProposal


class Stage(StrEnum):
    SHADOW = "shadow"
    SUGGEST = "suggest"
    APPROVE = "approve"
    ACT_ALONE = "act_alone"


@dataclass(frozen=True)
class Routed:
    proposal_id: str | None
    stage: Stage
    action: str  # logged | shown_to_rep | queued_for_approval | executed | already_executed | human_queue | no_write
    note: str = ""
    at: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))


def current_stage() -> Stage:
    return Stage(settings().rollout_stage)


def in_slice(p: RefundProposal) -> bool:
    """The narrow slice where acting alone was agreed, e.g. damage claims under a set amount."""
    s = settings()
    return p.reason in s.rollout_slice_reasons and p.amount <= Decimal(s.rollout_slice_max_rupees)


def log_only(p: RefundProposal) -> Routed:
    return Routed(p.proposal_id, Stage.SHADOW, "logged", "compared later with what the rep did")


def show_to_rep(p: RefundProposal) -> Routed:
    return Routed(p.proposal_id, Stage.SUGGEST, "shown_to_rep", "the rep decides; edits count as overrides")


def queue_for_approval(p: RefundProposal, stage: Stage = Stage.APPROVE) -> Routed:
    return Routed(p.proposal_id, stage, "queued_for_approval", f"approver: {p.approver}")


def human_queue(p: RefundProposal, stage: Stage, reason: str) -> Routed:
    return Routed(p.proposal_id, stage, "human_queue", reason)


def execute(p: RefundProposal, ledger: store.RefundLedger) -> Routed:
    # Executed by the rollout service under its own identity; the agent's principal still
    # holds no refunds:execute scope. At most once per proposal: a retried ticket gets the same
    # proposal back from the ledger, and routing it again must not move the money again.
    _, now = ledger.execute_proposal(p.proposal_id, p.order_id, float(p.amount), by="rollout:act_alone")
    if not now:
        return Routed(p.proposal_id, Stage.ACT_ALONE, "already_executed", "a retry; the refund was not repeated")
    return Routed(p.proposal_id, Stage.ACT_ALONE, "executed", f"inside the slice, Rs {p.amount:,.2f}")


def route(p: RefundProposal, stage: Stage, ledger: store.RefundLedger) -> Routed:
    if flags.on(flags.KILL_WRITES):
        return human_queue(p, stage, "kill_writes flag is on")
    if stage is Stage.SHADOW:   return log_only(p)  # noqa: E701
    if stage is Stage.SUGGEST:  return show_to_rep(p)  # noqa: E701
    if stage is Stage.APPROVE or not in_slice(p): return queue_for_approval(p, stage)  # noqa: E701
    return execute(p, ledger)  # ACT_ALONE, and only inside the agreed slice


def route_decision(decision: Decision, ledger: store.RefundLedger, stage: Stage | None = None) -> Routed:
    """Apply the stage to what agent.handle() returned. Only refund proposals are routed."""
    stage = stage or current_stage()
    proposal = next((RefundProposal.model_validate(p) for p in ledger.proposals.values()
                     if p["proposal_id"] == decision.proposal_id), None)
    if proposal is None:
        return Routed(None, stage, "no_write", f"{decision.outcome} / {decision.reason_code}")
    return route(proposal, stage, ledger)
