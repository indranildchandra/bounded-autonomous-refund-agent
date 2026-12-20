"""The customer's systems, simulated: an order service, a customer service and a refund ledger.

This module plays the part of code the agent team does not own. It returns raw JSON
payloads, exactly as an HTTP API would, and it changes without telling anyone:

* API v1 (default): money in whole rupees, e.g. `"unit_price": 499`.
* API v2: the customer's pricing team moved to integer minor units (paise) to stop float
  rounding bugs. Same field names; `"unit_price": 49900`, plus a new `"money_unit": "minor"`
  field announced in a changelog nobody on the agent team reads. A reasonable change.
* API v3: adds a `tax_breakdown` object. Used to show a contract failing closed.

Select with STORE_API_VERSION=1|2|3.
"""

from __future__ import annotations

import copy
import hashlib
import json
import threading
import time
from datetime import UTC, datetime
from typing import Any

from .config import ROOT, settings

_DATA = json.loads((ROOT / "data" / "store.json").read_text())


class NotFound(LookupError):
    pass


def _latency() -> None:
    ms = settings().store_latency_ms
    if ms:
        time.sleep(ms / 1000)


def get_order(order_id: str) -> dict[str, Any]:
    """GET /orders/{order_id} on the customer's order service."""
    _latency()
    if order_id not in _DATA["orders"]:
        raise NotFound(f"order {order_id} not found")
    order = copy.deepcopy(_DATA["orders"][order_id])
    order["currency"] = "INR"
    version = settings().store_api_version
    if version >= 2:
        order["money_unit"] = "minor"
        for item in order["items"]:
            item["unit_price"] = int(item["unit_price"] * 100)
    if version >= 3:
        order["tax_breakdown"] = {"gst_rate": 0.18, "inclusive": True}
    return order


def get_customer(customer_id: str) -> dict[str, Any]:
    """GET /customers/{customer_id} on the customer's CRM."""
    _latency()
    if customer_id not in _DATA["customers"]:
        raise NotFound(f"customer {customer_id} not found")
    return copy.deepcopy(_DATA["customers"][customer_id])


class RefundLedger:
    """Where refund proposals land for a human to approve. Idempotent on the proposal key."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.proposals: dict[str, dict[str, Any]] = {}
        self.executed: list[dict[str, Any]] = []

    def submit_proposal(self, proposal: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Returns (proposal, created). A retry with the same key returns the original proposal."""
        key = proposal["idempotency_key"]
        with self._lock:
            if key in self.proposals:
                return self.proposals[key], False
            stored = {
                **proposal,
                "proposal_id": "RP-" + hashlib.sha256(key.encode()).hexdigest()[:8].upper(),
                "status": "pending_approval",
                "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
            self.proposals[key] = stored
            return stored, True

    def execute_proposal(self, proposal_id: str, order_id: str, amount: float, by: str) -> tuple[dict[str, Any], bool]:
        """Executes an approved proposal at most once. Returns (record, executed_now)."""
        with self._lock:
            done = next((r for r in self.executed if r.get("proposal_id") == proposal_id), None)
            if done is not None:
                return done, False
            record = {"proposal_id": proposal_id, "order_id": order_id, "amount": amount, "by": by,
                      "status": "refunded"}
            self.executed.append(record)
            return record, True

    def execute_refund(self, order_id: str, amount: float, by: str) -> dict[str, Any]:
        """Moves money. Only a human with refunds:execute should ever reach this."""
        record = {"order_id": order_id, "amount": amount, "by": by, "status": "refunded"}
        with self._lock:
            self.executed.append(record)
        return record
