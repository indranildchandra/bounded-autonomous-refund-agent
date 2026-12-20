from decimal import Decimal

import pytest

from refund_agent import store, tools
from refund_agent.identity import REFUND_ASSISTANT, Principal
from refund_agent.tracing import Tracer


def ctx(customer="C-1001", principal=REFUND_ASSISTANT):
    return tools.ToolContext(principal, Tracer("t", "t", None), store.RefundLedger(), customer)


def test_agent_cannot_move_money():
    c = ctx()
    with pytest.raises(tools.PermissionDenied):
        tools.issue_refund(c, order_id="ORD-5001", amount=Decimal("1"))
    span = c.tracer.spans[-1]
    assert span.status == "denied" and span.attrs["scope"] == "refunds:execute"
    assert c.ledger.executed == []


def test_agent_cannot_read_another_customers_order():
    with pytest.raises(tools.NotOrderOwner):
        tools.get_order(ctx(customer="C-1007"), order_id="ORD-5001")


def test_missing_scope_is_denied():
    nobody = Principal("agent:x", "nobody", frozenset())
    with pytest.raises(tools.PermissionDenied):
        tools.get_order(ctx(principal=nobody), order_id="ORD-5001")


def test_contract_violation_is_raised_and_traced(monkeypatch):
    monkeypatch.setenv("STORE_API_VERSION", "3")
    c = ctx()
    with pytest.raises(tools.ContractViolation, match="tax_breakdown"):
        tools.get_order(c, order_id="ORD-5001")
    assert c.tracer.spans[-1].status == "contract_violation"


def test_propose_is_idempotent():
    c = ctx()
    args = dict(order_id="ORD-5001", skus=["MUG-01"], amount=Decimal("499"), reason="damaged", approver="support_agent")
    first, second = tools.propose_refund(c, **args), tools.propose_refund(c, **args)
    assert first.proposal_id == second.proposal_id
    assert len(c.ledger.proposals) == 1
    assert c.tracer.spans[-1].attrs["duplicate"] is True
    assert first.status == "pending_approval"
