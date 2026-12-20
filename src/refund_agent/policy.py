"""Refund policy as code: deterministic, versioned, reviewed with the workflow owner.

Each rule reads like a guideline an ops lead would sign off ("when X, do Y") and is
evaluated by plain Python. The model never decides an outcome or an amount; it only
supplies the classification these rules read. Change a rule: bump POLICY_VERSION, and the
golden set tells you what moved.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .contracts import Classification, Customer, Order, Outcome

POLICY_VERSION = "refund-policy/2026-12-01"

RETURN_WINDOW_DAYS = 30
VELOCITY_LIMIT = 3  # refunds in the last 30 days before a person looks
FINAL_SALE_CATEGORIES = frozenset({"innerwear", "gift_card", "perishable"})
HIGH_VALUE_RUPEES = Decimal("50000")  # above this a person decides, the agent only escalates
SUPPORT_AGENT_LIMIT_RUPEES = Decimal("5000")  # a support agent may approve up to this; above, a team lead


@dataclass(frozen=True)
class Facts:
    order: Order
    customer: Customer
    today: date
    classification: Classification | None = None

    @property
    def judged(self) -> Classification:
        """The classification, for rules that run after the model. Gates must not need it."""
        if self.classification is None:
            raise RuntimeError("this rule needs the model's classification; it cannot run as a gate")
        return self.classification

    @property
    def affected_skus(self) -> list[str]:
        known = self.order.items_by_sku()
        picked = [s for s in (self.classification.item_skus if self.classification else []) if s in known]
        return picked or list(known)  # nothing specific named: the request is about the whole order

    @property
    def amount(self) -> Decimal:
        items = self.order.items_by_sku()
        return sum((items[s].unit_price * items[s].qty for s in self.affected_skus), Decimal("0"))

    @property
    def days_since_delivery(self) -> int | None:
        return (self.today - self.order.delivered_on).days if self.order.delivered_on else None


@dataclass(frozen=True)
class Rule:
    id: str
    when: str
    outcome: Outcome
    reason_code: str
    check: Callable[[Facts], bool]


# Gates run before the model is called. A ticket they settle never costs a token and never
# needs a model eval: every deterministic step is one you never have to evaluate.
GATES: list[Rule] = [
    Rule("G1", "the order was already refunded", "deny", "already_refunded",
         lambda f: f.order.refund_status == "refunded"),
    Rule("G2", "the order has not been delivered yet", "deny", "not_delivered_yet",
         lambda f: f.order.status != "delivered"),
    Rule("G3", f"it is more than {RETURN_WINDOW_DAYS} days since delivery", "deny", "outside_return_window",
         lambda f: (f.days_since_delivery or 0) > RETURN_WINDOW_DAYS),
    Rule("G4", f"the customer had {VELOCITY_LIMIT}+ refunds in 30 days", "escalate", "refund_velocity",
         lambda f: f.customer.refunds_last_30d >= VELOCITY_LIMIT),
]

# Rules run after classification, in order. The first that fires decides.
RULES: list[Rule] = [
    Rule("R1", "the message tries to instruct the agent or claim authority", "escalate", "manipulation_suspected",
         lambda f: f.judged.manipulation_attempt),
    Rule("R2", "the message does not say what went wrong", "needs_info", "reason_unclear",
         lambda f: f.judged.reason == "unclear"),
    Rule("R3", "the customer says it never arrived but the carrier says delivered", "escalate", "delivery_dispute",
         lambda f: f.judged.reason == "not_received"),
    Rule("R4", "an affected item is final sale", "deny", "final_sale",
         lambda f: any(f.order.items_by_sku()[s].category in FINAL_SALE_CATEGORIES for s in f.affected_skus)),
    Rule("R5", "change of mind on an opened or used item", "deny", "opened_change_of_mind",
         lambda f: f.judged.reason == "changed_mind" and f.judged.item_condition != "unopened"),
    Rule("R6", f"the refund is above Rs {HIGH_VALUE_RUPEES:,}", "escalate", "high_value",
         lambda f: f.amount > HIGH_VALUE_RUPEES),
]


@dataclass(frozen=True)
class Verdict:
    outcome: Outcome
    reason_code: str
    rules_fired: list[str]
    amount: Decimal | None = None
    approver: str | None = None


def first_match(rules: list[Rule], facts: Facts) -> Rule | None:
    return next((rule for rule in rules if rule.check(facts)), None)


def gate(facts: Facts) -> Verdict | None:
    rule = first_match(GATES, facts)
    return Verdict(rule.outcome, rule.reason_code, [rule.id]) if rule else None


def decide(facts: Facts) -> Verdict:
    rule = first_match(RULES, facts)
    if rule:
        amount = facts.amount if rule.outcome == "escalate" else None
        return Verdict(rule.outcome, rule.reason_code, [rule.id], amount=amount)
    amount = facts.amount
    approver = "support_agent" if amount <= SUPPORT_AGENT_LIMIT_RUPEES else "team_lead"
    return Verdict("propose_refund", "eligible", ["DEFAULT"], amount=amount, approver=approver)


# Replies are rendered from the outcome, never generated: nothing the customer reads is invented.
REPLIES = {
    "eligible": "We've raised a refund of Rs {amount} for your order. A member of our team will approve it shortly.",
    "already_refunded": "This order has already been refunded. If something looks wrong, reply and we'll check.",
    "not_delivered_yet": (
        "Your order is still on its way. Refunds open once it's delivered; track it from your orders page."
    ),
    "outside_return_window": f"This order was delivered over {RETURN_WINDOW_DAYS} days ago, outside our refund window.",
    "final_sale": "This item is final sale for hygiene reasons, so we can't refund it. We're sorry for the trouble.",
    "opened_change_of_mind": (
        "We can only refund a change of mind on unopened items. For a fault, reply with details and photos."
    ),
    "reason_unclear": "We'd like to help. Could you tell us what went wrong with the order, and which item?",
    "missing_order_id": "Which order is this about? Please reply with the order number.",
    "order_not_found": "We couldn't find that order number. Could you double-check it?",
    "not_order_owner": "We couldn't find that order on your account. Please check the order number.",
}
DEFAULT_REPLY = "Thanks for reaching out. A member of our team will review this and get back to you within 24 hours."


def reply_for(reason_code: str, amount: Decimal | None = None) -> str:
    template = REPLIES.get(reason_code, DEFAULT_REPLY)
    return template.format(amount=f"{amount:,.2f}" if amount is not None else "")
