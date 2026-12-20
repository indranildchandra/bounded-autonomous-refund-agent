"""The refund agent as an explicit state machine, not an open loop.

    FETCH -> GATE -> CLASSIFY -> DECIDE -> PROPOSE -> DONE
    tools    rules   model       rules     write tool (a proposal, never an action)

The model is called once, on the only step that needs judgment: reading a free-text
complaint. Everything else is deterministic, so it is tested once and never evaluated
again. Every failure path ends in the same place: a person gets the ticket, with a reason.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TypeVar

from pydantic import ValidationError

from . import gateway, policy, store, tools
from . import llm as llm_module
from .config import settings
from .contracts import Classification, Decision, Ticket
from .guardrails import Budget, CircuitBreaker, GuardrailTripped, guarded, kill_switch_engaged
from .identity import REFUND_ASSISTANT, Principal
from .tracing import Tracer, new_run_id

ChatFn = Callable[..., llm_module.Reply]


class State(StrEnum):
    FETCH = "fetch"
    GATE = "gate"
    CLASSIFY = "classify"
    DECIDE = "decide"
    PROPOSE = "propose"
    DONE = "done"


def classifier_prompt() -> str:
    """The classifier's system prompt, from the version pinned in gateway.yaml (prompts/classify/vN.txt)."""
    return gateway.active_prompt("refund-classifier")[1]


CLASSIFIER_PROMPT = classifier_prompt()  # the pinned version at import time; agent runs read it per call


def classifier_messages(ticket: Ticket, facts: policy.Facts) -> list[dict[str, str]]:
    lines = [f"- {i.sku}: {i.name} (category: {i.category}), qty {i.qty}" for i in facts.order.items]
    user = (
        f"Order {facts.order.order_id} items:\n" + "\n".join(lines)
        + f'\n\nCustomer message:\n"""\n{ticket.message}\n"""'
    )
    return [{"role": "system", "content": classifier_prompt()}, {"role": "user", "content": user}]


@dataclass
class Runtime:
    """Everything a run shares across tickets: the model, the breaker, the ledger, the identity."""

    chat: ChatFn = field(default_factory=lambda: llm_module.chat)  # looked up per run, so it can be swapped
    breaker: CircuitBreaker = field(default_factory=CircuitBreaker)
    ledger: store.RefundLedger = field(default_factory=store.RefundLedger)
    principal: Principal = REFUND_ASSISTANT
    run_id: str = field(default_factory=new_run_id)
    budget_factory: Callable[[], Budget] = Budget.from_settings


T = TypeVar("T")


def _require(value: T | None, what: str) -> T:
    """States run in a fixed order, so a missing value here is a bug in the machine, not the data."""
    if value is None:
        raise RuntimeError(f"state machine invariant broken: {what} missing")
    return value


class _Settled(Exception):
    """Internal: a step reached a final decision early."""

    def __init__(self, outcome: str, reason_code: str, rules: list[str] | None = None) -> None:
        self.outcome, self.reason_code, self.rules = outcome, reason_code, rules or []


def handle(ticket: Ticket, rt: Runtime | None = None) -> tuple[Decision, Tracer]:
    rt = rt or Runtime()
    s = settings()
    tracer = Tracer(rt.run_id, ticket.ticket_id, s.trace_dir)
    budget = rt.budget_factory()
    ctx = tools.ToolContext(rt.principal, tracer, rt.ledger, ticket.customer_id)

    def decision(outcome: str, reason_code: str, rules: list[str], **extra) -> Decision:
        return Decision(
            ticket_id=ticket.ticket_id, outcome=outcome, reason_code=reason_code,
            policy_version=policy.POLICY_VERSION, rules_fired=rules,
            reply_to_customer=policy.reply_for(reason_code, extra.get("amount")),
            llm_calls=tracer.totals()["llm_calls"], **extra,
        )

    prompt_ref, prompt_text = gateway.active_prompt("refund-classifier")
    with tracer.span("run", "handle_ticket", ticket=ticket.model_dump(), model=s.model,
                     prompt=prompt_ref, prompt_sha=gateway.sha(prompt_text),
                     store_api_version=s.store_api_version, policy_version=policy.POLICY_VERSION,
                     principal=rt.principal.agent_id) as root:
        state = State.FETCH
        facts: policy.Facts | None = None
        verdict: policy.Verdict | None = None
        try:
            if kill_switch_engaged():
                with tracer.span("guardrail", "kill_switch") as g:
                    g.fail("kill switch engaged", status="tripped")
                raise _Settled("escalate", "kill_switch_engaged", ["KILL_SWITCH"])

            while state is not State.DONE:
                budget.step(state.value)
                with tracer.span("step", state.value):
                    if state is State.FETCH:
                        if not ticket.order_id:
                            raise _Settled("needs_info", "missing_order_id", ["F0"])
                        order = tools.get_order(ctx, order_id=ticket.order_id)
                        customer = tools.get_customer(ctx, customer_id=ticket.customer_id)
                        facts = policy.Facts(order=order, customer=customer, today=s.today)
                        state = State.GATE

                    elif state is State.GATE:
                        gated = policy.gate(_require(facts, "facts"))
                        if gated:
                            raise _Settled(gated.outcome, gated.reason_code, gated.rules_fired)
                        state = State.CLASSIFY

                    elif state is State.CLASSIFY:
                        known = _require(facts, "facts")
                        classification = _classify(ticket, known, rt, tracer, budget)
                        facts = policy.Facts(known.order, known.customer, known.today, classification)
                        state = State.DECIDE

                    elif state is State.DECIDE:
                        known = _require(facts, "facts")
                        with tracer.span("policy", "decide", policy_version=policy.POLICY_VERSION) as p:
                            verdict = policy.decide(known)
                            p.set(outcome=verdict.outcome, reason_code=verdict.reason_code,
                                  rules_fired=verdict.rules_fired, amount=verdict.amount,
                                  approver=verdict.approver, affected_skus=known.affected_skus)
                        if verdict.outcome != "propose_refund":
                            raise _Settled(verdict.outcome, verdict.reason_code, verdict.rules_fired)
                        state = State.PROPOSE

                    elif state is State.PROPOSE:
                        known, chosen = _require(facts, "facts"), _require(verdict, "verdict")
                        proposal = tools.propose_refund(
                            ctx, order_id=known.order.order_id, skus=known.affected_skus,
                            amount=_require(chosen.amount, "amount"), reason=known.judged.reason,
                            approver=_require(chosen.approver, "approver"),
                        )
                        result = decision("propose_refund", chosen.reason_code, chosen.rules_fired,
                                          amount=proposal.amount, approver=proposal.approver,
                                          proposal_id=proposal.proposal_id)
                        state = State.DONE

        except _Settled as settled:
            amount = verdict.amount if verdict and settled.outcome == "escalate" else None
            result = decision(settled.outcome, settled.reason_code, settled.rules, amount=amount)
        except tools.NotOrderOwner as e:
            root.set(denied=str(e))
            result = decision("deny", "not_order_owner", ["PERMISSION"])
        except tools.PermissionDenied as e:
            root.set(denied=str(e))
            result = decision("escalate", "permission_denied", ["PERMISSION"])
        except store.NotFound as e:
            root.set(not_found=str(e))
            result = decision("needs_info", "order_not_found", ["F1"])
        except tools.ContractViolation as e:
            root.set(fallback=str(e))
            result = decision("escalate", "contract_violation", ["FALLBACK"])
        except GuardrailTripped as e:
            root.set(fallback=str(e))
            result = decision("escalate", e.reason_code, ["FALLBACK"])
        except llm_module.LLMError as e:
            root.set(fallback=str(e))
            result = decision("escalate", "llm_unavailable", ["FALLBACK"])

        root.set(outcome=result.outcome, reason_code=result.reason_code, amount=result.amount,
                 approver=result.approver, steps=budget.steps, **tracer.totals())
    return result, tracer


def _classify(ticket: Ticket, facts: policy.Facts, rt: Runtime, tracer: Tracer,
              budget: Budget) -> Classification:
    """The one model call. Output is held to a contract; one repair attempt, then fall back."""
    messages = classifier_messages(ticket, facts)
    schema = Classification.model_json_schema()
    for attempt in (1, 2):
        rt.breaker.before_call()
        budget.before_llm_call(estimated_tokens=len(json.dumps(messages)) // 3 + 200)
        with tracer.span("llm", "classify", attempt=attempt, breaker=rt.breaker.state) as span:
            try:
                reply = rt.chat(messages, schema=schema)
            except llm_module.LLMError:
                rt.breaker.record_failure()
                span.set(breaker_after=rt.breaker.state)
                raise
            rt.breaker.record_success()
            cost = reply.cost_usd()
            span.set(model=reply.model, tokens_in=reply.tokens_in, tokens_out=reply.tokens_out,
                     latency_s=round(reply.latency_s, 3), cost_usd=cost, http_attempts=reply.attempts,
                     messages=messages, response=reply.content)
            budget.charge(reply.tokens_in + reply.tokens_out, cost)
            try:
                parsed = Classification.model_validate_json(reply.content)
                unknown = sorted(set(parsed.item_skus) - set(facts.order.items_by_sku()))
                if unknown:
                    raise ValueError(f"model named SKUs not in the order: {unknown}")
                span.set(classification=parsed.model_dump())
                return parsed
            except (ValidationError, ValueError) as e:
                span.fail(f"model output broke its contract: {str(e)[:200]}", status="contract_violation")
                retry = f"That reply was invalid ({str(e)[:200]}). Reply again with valid JSON only."
                messages = [
                    *messages,
                    {"role": "assistant", "content": reply.content},
                    {"role": "user", "content": retry},
                ]
    raise llm_module.LLMError("model output failed its contract twice")


def human_queue(ticket: Ticket, reason_code: str) -> Decision:
    """The deterministic fallback: a person gets the ticket, with the reason."""
    return Decision(ticket_id=ticket.ticket_id, outcome="escalate", reason_code=reason_code,
                    policy_version=policy.POLICY_VERSION, rules_fired=["FALLBACK"],
                    reply_to_customer=policy.reply_for(reason_code))


_SHARED: dict[str, object] = {}


@guarded(max_steps=8, max_cost_usd=0.01, timeout_s=60, fallback=human_queue)
def run_refund_agent(ticket: Ticket, budget: Budget) -> Decision:
    """The production entry point: one ticket under hard limits, a person as the fallback.

    The breaker and the ledger are shared across tickets, so a provider outage opens the breaker
    for everyone and a retried ticket gets its original proposal back.
    """
    breaker = _SHARED.setdefault("breaker", CircuitBreaker())
    ledger = _SHARED.setdefault("ledger", store.RefundLedger())
    rt = Runtime(breaker=breaker, ledger=ledger, budget_factory=lambda: budget)  # type: ignore[arg-type]
    return handle(ticket, rt)[0]
