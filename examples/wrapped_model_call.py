"""Slide 10: the model call, wrapped like any dependency.

    breaker.before_call()                                              # stop calling a provider that is down
    resp = chat(state.context(), schema=STEP_SCHEMA, timeout_s=20)     # bound every call (retries inside)
    budget.charge(resp.tokens_in + resp.tokens_out, resp.cost_usd())   # hard cap per run
    trace.record("llm.decide", run_id=state.run_id, model=resp.model, response=resp.content)  # replayable
    return Classification.model_validate_json(resp.content)            # a contract on the model too

This is the agent's classify step (agent._classify) reduced to its five essentials, built from
the same parts: llm.chat (timeout, retries with backoff on 408/429/5xx), Budget, CircuitBreaker,
Tracer and the Classification contract. Run: python examples/wrapped_model_call.py   (--offline: no model)
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from _offline import chat_for
from pydantic import ValidationError

from refund_agent import agent, evals, llm, policy, store, tools
from refund_agent.config import settings
from refund_agent.contracts import Classification, Ticket
from refund_agent.guardrails import Budget, BudgetExceeded, CircuitBreaker
from refund_agent.identity import REFUND_ASSISTANT
from refund_agent.tracing import Tracer, new_run_id
from refund_agent.ui import c, rule

STEP_SCHEMA = Classification.model_json_schema()


@dataclass
class RunState:
    run_id: str
    ticket: Ticket
    facts: policy.Facts

    def context(self) -> list[dict[str, str]]:
        return agent.classifier_messages(self.ticket, self.facts)


def decide_next_step(state: RunState, *, chat: Any, budget: Budget, breaker: CircuitBreaker,
                     trace: Tracer) -> Classification:
    breaker.before_call()                                              # stop calling a provider that is down
    try:
        resp = chat(state.context(), schema=STEP_SCHEMA, timeout_s=20)  # bound every call (retries inside)
    except llm.LLMError:
        breaker.record_failure()
        raise
    breaker.record_success()
    budget.charge(resp.tokens_in + resp.tokens_out, resp.cost_usd())   # hard cap per run
    trace.record("llm.decide", run_id=state.run_id, model=resp.model, response=resp.content)  # replayable
    return Classification.model_validate_json(resp.content)            # a contract on the model too


def run_state(case_id: str, run_id: str) -> RunState:
    case = next(c for c in evals.load_cases() if c["id"] == case_id)
    ticket = evals.ticket_for(case)
    ctx = tools.ToolContext(REFUND_ASSISTANT, Tracer(run_id, ticket.ticket_id, None), store.RefundLedger(),
                            ticket.customer_id)
    order = tools.get_order(ctx, order_id=ticket.order_id)
    customer = tools.get_customer(ctx, customer_id=ticket.customer_id)
    return RunState(run_id, ticket, policy.Facts(order, customer, settings().today))


def main(argv: list[str] | None = None) -> int:
    args = argparse.ArgumentParser(description=__doc__).parse_known_args(argv)[1]
    chat = chat_for("--offline" in args)
    run_id = new_run_id()
    state = run_state("GS-01", run_id)
    trace = Tracer(run_id, "wrapped-call", settings().trace_dir)
    print(rule("the model call, wrapped like any dependency"))

    step = decide_next_step(state, chat=chat, budget=Budget.from_settings(), breaker=CircuitBreaker(), trace=trace)
    print(f"  contract ok    {step.reason}, items {step.item_skus}, manipulation={step.manipulation_attempt}")
    record = next(s for s in trace.spans if s.name == "llm.decide")
    print(f"  traced         llm.decide  model={record.attrs['model']}  -> {trace.path.relative_to(Path.cwd())}"
          if trace.path and trace.path.is_relative_to(Path.cwd()) else f"  traced         llm.decide  {trace.path}")

    try:
        decide_next_step(state, chat=chat, budget=Budget(max_tokens=50, max_cost_usd=0.01, max_steps=8),
                         breaker=CircuitBreaker(), trace=trace)
    except BudgetExceeded as e:
        print(c(f"  budget cap     {e}", "yellow"))

    def prose(*_: Any, **__: Any) -> llm.Reply:
        return llm.Reply("Sure, refund them!", [], {}, "scripted", 10, 5, 0.0)

    try:
        decide_next_step(state, chat=prose, budget=Budget.from_settings(), breaker=CircuitBreaker(), trace=trace)
    except ValidationError:
        print(c("  contract       a reply that is not the schema raises instead of becoming a step", "yellow"))

    def down(*_: Any, **__: Any) -> llm.Reply:
        raise llm.LLMError("timed out after retries")

    breaker = CircuitBreaker(threshold=2, cooldown_s=60)
    outcomes = []
    for _ in range(4):
        try:
            decide_next_step(state, chat=down, budget=Budget.from_settings(), breaker=breaker, trace=trace)
        except Exception as e:
            outcomes.append(type(e).__name__)
    print(c(f"  breaker        provider down, 4 calls: {', '.join(outcomes)}", "yellow"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
