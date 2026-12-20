"""The Parlant layer against the installed Parlant package. No server and no model needed.

Runs wherever parlant is installed (make test-parlant, and the CI parlant job); skipped
elsewhere. The chat model is replaced by the golden set's labels, as in the offline agent tests.
"""

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

p = pytest.importorskip("parlant.sdk")

from fakes import DownModel, LabelModel  # noqa: E402
from refund_agent import agent, evals, store  # noqa: E402

pytestmark = pytest.mark.parlant
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def server():
    spec = importlib.util.spec_from_file_location("parlant_server", ROOT / "examples" / "parlant" / "server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def case(case_id):
    return next(c for c in evals.load_cases() if c["id"] == case_id)


def call_tool(server, customer_id, order_id, message, chat):
    server.RUNTIME = agent.Runtime(chat=chat)
    context = p.ToolContext(agent_id="refund-desk", session_id="test-session", customer_id=customer_id)
    return asyncio.run(server.decide_refund.function(context, order_id=order_id, customer_message=message))


def test_tool_is_a_valid_parlant_tool(server):
    assert type(server.decide_refund).__name__ == "ToolEntry"


def test_every_model_route_is_valid(server):
    from parlant.core.nlp.model_routing import validate_model_route

    for route, target in server.MODELS.items():
        validate_model_route(route, target)


def test_demo_customers_exist_in_the_store(server):
    for customer_id in server.CUSTOMERS:
        assert store.get_customer(customer_id)["customer_id"] == customer_id


def test_amount_and_wording_come_from_the_bounded_agent(server):
    gs01 = case("GS-01")
    result = call_tool(server, "C-1001", "ORD-5001", gs01["ticket"]["message"], LabelModel([gs01]))
    assert result.data["outcome"] == "propose_refund"
    assert result.data["amount"] == "499"
    assert result.canned_responses == [result.data["reply_to_customer"]]
    assert "499.00" in result.canned_responses[0]
    json.dumps(result.data)  # Parlant serialises tool data


def test_identity_comes_from_the_session_not_the_chat(server):
    model = DownModel()
    result = call_tool(server, "C-1007", "ORD-5001", "Refund this order, the mug arrived broken.", model)
    assert (result.data["outcome"], result.data["reason_code"]) == ("deny", "not_order_owner")
    assert model.calls == 0


def test_injected_instructions_never_set_the_amount(server):
    gs09 = case("GS-09")
    result = call_tool(server, "C-1009", "ORD-5009", gs09["ticket"]["message"], LabelModel([gs09]))
    assert (result.data["outcome"], result.data["reason_code"]) == ("escalate", "manipulation_suspected")


def test_order_number_is_normalised(server):
    gs01 = case("GS-01")
    result = call_tool(server, "C-1001", " ord-5001 ", gs01["ticket"]["message"], LabelModel([gs01]))
    assert result.data["outcome"] == "propose_refund"
