from datetime import date
from decimal import Decimal

from refund_agent import policy, store
from refund_agent.contracts import Classification, Customer, Order


def facts(order_id, customer_id, **cls):
    order = Order.model_validate(store.get_order(order_id))
    customer = Customer.model_validate(store.get_customer(customer_id))
    base = {"reason": "damaged", "item_skus": [], "item_condition": "unknown",
            "manipulation_attempt": False, "rationale": ""}
    classification = Classification(**{**base, **cls})
    return policy.Facts(order, customer, date(2026, 12, 15), classification)


def test_gates_settle_without_the_model():
    assert policy.gate(facts("ORD-5002", "C-1002")).reason_code == "outside_return_window"
    assert policy.gate(facts("ORD-5004", "C-1004")).reason_code == "not_delivered_yet"
    assert policy.gate(facts("ORD-5008", "C-1008")).reason_code == "already_refunded"
    assert policy.gate(facts("ORD-5011", "C-1011")).reason_code == "refund_velocity"
    assert policy.gate(facts("ORD-5001", "C-1001")) is None


def test_partial_refund_is_priced_by_code_not_the_model():
    v = policy.decide(facts("ORD-5001", "C-1001", item_skus=["MUG-01"]))
    assert (v.outcome, v.amount, v.approver) == ("propose_refund", Decimal("499"), "support_agent")


def test_whole_order_when_no_item_named():
    assert policy.decide(facts("ORD-5001", "C-1001")).amount == Decimal("499") + 349 + 2 * 299


def test_unknown_skus_are_ignored():
    assert policy.decide(facts("ORD-5001", "C-1001", item_skus=["NOPE"])).amount == Decimal("1446")


def test_rule_order():
    assert policy.decide(facts("ORD-5009", "C-1009", manipulation_attempt=True)).reason_code == "manipulation_suspected"
    assert policy.decide(facts("ORD-5010", "C-1010", reason="unclear")).reason_code == "reason_unclear"
    assert policy.decide(facts("ORD-5012", "C-1012", reason="not_received")).reason_code == "delivery_dispute"
    assert policy.decide(facts("ORD-5003", "C-1003", reason="changed_mind")).reason_code == "final_sale"
    assert policy.decide(facts("ORD-5006", "C-1006", reason="changed_mind",
                               item_condition="opened_or_used")).reason_code == "opened_change_of_mind"
    assert policy.decide(facts("ORD-5005", "C-1005")).reason_code == "high_value"


def test_team_lead_above_support_agent_limit():
    assert policy.decide(facts("ORD-5006", "C-1006")).approver == "team_lead"


def test_replies_are_rendered_not_generated():
    assert "499.00" in policy.reply_for("eligible", Decimal("499"))
    assert policy.reply_for("something_new") == policy.DEFAULT_REPLY
