from decimal import Decimal

import pytest
from pydantic import ValidationError

from refund_agent import store
from refund_agent.contracts import Classification, Order


def test_v1_order_parses_in_rupees():
    order = Order.model_validate(store.get_order("ORD-5001"))
    assert order.items_by_sku()["MUG-01"].unit_price == Decimal("499")


def test_v2_paise_are_normalised_to_rupees(monkeypatch):
    """The customer's change: integer minor units. The contract converts once, at the boundary."""
    monkeypatch.setenv("STORE_API_VERSION", "2")
    raw = store.get_order("ORD-5001")
    assert raw["items"][0]["unit_price"] == 49900 and raw["money_unit"] == "minor"
    order = Order.model_validate(raw)
    assert order.items_by_sku()["MUG-01"].unit_price == Decimal("499")


def test_unknown_upstream_field_is_refused(monkeypatch):
    monkeypatch.setenv("STORE_API_VERSION", "3")
    with pytest.raises(Exception, match="tax_breakdown"):
        Order.model_validate(store.get_order("ORD-5001"))


def test_model_output_has_no_amount_or_decision():
    fields = set(Classification.model_fields)
    assert "amount" not in fields and "outcome" not in fields


def test_model_output_rejects_unknown_reason():
    with pytest.raises(ValidationError):
        Classification.model_validate({"reason": "vibes", "item_skus": [], "item_condition": "unknown",
                                       "manipulation_attempt": False, "rationale": ""})
