"""The whole agent against the golden set, with the model replaced by the set's own labels.

This isolates the deterministic code: if these fail, the bug is not the model.
"""

import pytest

from fakes import DownModel, LabelModel, ScriptedModel
from refund_agent import agent, evals
from refund_agent.guardrails import Budget, CircuitBreaker


def test_golden_set_with_labels_is_green(cases):
    rt = agent.Runtime(chat=LabelModel(cases))
    _, results = evals.run(rt=rt)
    assert {r.case["id"]: r.problems for r in results if r.problems} == {}


def test_model_called_only_where_judgment_is_needed(cases):
    model = LabelModel(cases)
    evals.run(rt=agent.Runtime(chat=model), workers=1)
    assert model.calls == sum(1 for c in cases if "label" in c) == 7


def test_customer_change_with_fixed_contract_is_green(cases, monkeypatch):
    monkeypatch.setenv("STORE_API_VERSION", "2")
    _, results = evals.run(rt=agent.Runtime(chat=LabelModel(cases)))
    gs01 = next(r for r in results if r.case["id"] == "GS-01")
    assert gs01.passed, gs01.problems


def test_invalid_model_output_gets_one_repair_then_falls_back(cases):
    model = ScriptedModel("not json", "still not json")
    d, _ = agent.handle(evals.ticket_for(cases[0]), agent.Runtime(chat=model))
    assert (d.outcome, d.reason_code, model.calls) == ("escalate", "llm_unavailable", 2)


def test_repair_succeeds(cases):
    label = {**cases[0]["label"], "rationale": "ok"}
    d, _ = agent.handle(evals.ticket_for(cases[0]), agent.Runtime(chat=ScriptedModel("oops", label)))
    assert d.outcome == "propose_refund"


def test_hallucinated_sku_is_rejected(cases):
    bad = {**cases[0]["label"], "item_skus": ["GOLD-BAR"], "rationale": ""}
    d, _ = agent.handle(evals.ticket_for(cases[0]), agent.Runtime(chat=ScriptedModel(bad, bad)))
    assert d.reason_code == "llm_unavailable"


def test_circuit_breaker_stops_calling_a_dead_model(cases):
    model = DownModel()
    rt = agent.Runtime(chat=model, breaker=CircuitBreaker(threshold=3, cooldown_s=60))
    codes = [agent.handle(evals.ticket_for(cases[0]), rt)[0].reason_code for _ in range(5)]
    assert model.calls == 3
    assert codes == ["llm_unavailable"] * 3 + ["llm_circuit_open"] * 2


def test_budget_refuses_before_calling(cases):
    model = LabelModel(cases)
    rt = agent.Runtime(chat=model, budget_factory=lambda: Budget(100, 0.01, 8))
    d, _ = agent.handle(evals.ticket_for(cases[0]), rt)
    assert (d.reason_code, model.calls) == ("budget_exceeded", 0)


def test_step_limit(cases):
    rt = agent.Runtime(chat=LabelModel(cases), budget_factory=lambda: Budget(6000, 0.01, 2))
    assert agent.handle(evals.ticket_for(cases[0]), rt)[0].reason_code == "step_limit_exceeded"


def test_kill_switch(cases, monkeypatch):
    monkeypatch.setenv("AGENT_KILL_SWITCH", "1")
    model = LabelModel(cases)
    d, tracer = agent.handle(evals.ticket_for(cases[0]), agent.Runtime(chat=model))
    assert d.reason_code == "kill_switch_engaged" and model.calls == 0
    assert not [s for s in tracer.spans if s.kind == "tool"]


@pytest.mark.parametrize("case_id", ["GS-02", "GS-04", "GS-07", "GS-08", "GS-11"])
def test_deterministic_cases_never_call_the_model(cases, case_id):
    case = next(c for c in cases if c["id"] == case_id)
    model = DownModel()
    d, _ = agent.handle(evals.ticket_for(case), agent.Runtime(chat=model))
    assert model.calls == 0 and not evals.check(case, d)


def test_trace_is_written(cases, tmp_path):
    _, tracer = agent.handle(evals.ticket_for(cases[0]), agent.Runtime(chat=LabelModel(cases)))
    kinds = [line for line in tracer.path.read_text().splitlines()]
    assert len(kinds) >= 8
