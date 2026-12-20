"""Slide 18: agents query like a curious intern with a corporate card. Give them a few narrow queries.

    @cached(ttl_s=300)
    def order_summary(order_id: str, *, actor: User) -> OrderSummary:
        rows = governed.query("order_summary_v1", order_id=order_id, as_user=actor, limit=50)
        return OrderSummary.from_rows(rows)

The agent never writes SQL. It calls named queries on a thin read layer: cached, row-limited,
and run through governed views that apply the caller's access rules. The "warehouse" here is an
in-memory SQLite database built from the store's data. Run: python examples/read_layer.py   (no model needed)
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from functools import wraps
from pathlib import Path
from typing import Any, ClassVar, TypeVar

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pydantic import BaseModel

from refund_agent.config import ROOT
from refund_agent.ui import c, money, rule

T = TypeVar("T")


@dataclass(frozen=True)
class User:
    id: str
    role: str                       # "support_rep" sees assigned customers; "customer" sees their own
    customers: frozenset[str]


class Warehouse:
    """The expensive system of record. Counts every query that reaches it."""

    def __init__(self) -> None:
        self.db, self.queries = sqlite3.connect(":memory:", check_same_thread=False), 0
        self.db.executescript(
            "CREATE TABLE orders (order_id TEXT, customer_id TEXT, status TEXT, delivered_on TEXT, refund_status TEXT);"
            "CREATE TABLE order_items (order_id TEXT, sku TEXT, name TEXT, qty INT, unit_price_rupees TEXT);")
        data = json.loads((ROOT / "data" / "store.json").read_text())
        for o in data["orders"].values():
            self.db.execute("INSERT INTO orders VALUES (?,?,?,?,?)",
                            (o["order_id"], o["customer_id"], o["status"], o["delivered_on"], o["refund_status"]))
            for i in o["items"]:
                self.db.execute("INSERT INTO order_items VALUES (?,?,?,?,?)",
                                (o["order_id"], i["sku"], i["name"], i["qty"], str(i["unit_price"])))

    def run(self, sql: str, params: dict[str, Any]) -> list[tuple]:
        self.queries += 1
        return self.db.execute(sql, params).fetchall()


class Governed:
    """Named, reviewed queries over governed views. No raw SQL in, row limits and access rules applied."""

    QUERIES: ClassVar[dict[str, str]] = {
        "order_summary_v1": (
            "SELECT o.order_id, o.customer_id, o.status, o.delivered_on, o.refund_status, i.sku, i.name, i.qty, "
            "i.unit_price_rupees FROM orders o JOIN order_items i ON i.order_id = o.order_id "
            "WHERE o.order_id = :order_id AND o.customer_id IN (SELECT value FROM json_each(:allowed)) LIMIT :limit"
        ),
    }

    def __init__(self, warehouse: Warehouse) -> None:
        self.warehouse = warehouse

    def query(self, name: str, *, as_user: User, limit: int, **params: Any) -> list[tuple]:
        if name not in self.QUERIES:
            raise PermissionError(f"{name!r} is not a published query")
        allowed = json.dumps(sorted(as_user.customers))      # the view applies the caller's access rules
        return self.warehouse.run(self.QUERIES[name], {**params, "allowed": allowed, "limit": min(limit, 50)})


def cached(ttl_s: float) -> Callable[[Callable[..., T]], Callable[..., T]]:
    def decorate(fn: Callable[..., T]) -> Callable[..., T]:
        store: dict[tuple, tuple[float, T]] = {}

        @wraps(fn)
        def call(*args: Any, actor: User, **kwargs: Any) -> T:
            key = (args, actor, tuple(sorted(kwargs.items())))   # cache per caller: access rules differ
            hit = store.get(key)
            if hit and time.monotonic() - hit[0] < ttl_s:
                return hit[1]
            value = fn(*args, actor=actor, **kwargs)
            store[key] = (time.monotonic(), value)
            return value

        call.cache_clear = store.clear  # type: ignore[attr-defined]
        return call

    return decorate


class OrderSummary(BaseModel):
    order_id: str
    status: str
    refund_status: str
    total_rupees: Decimal
    items: list[str]

    @classmethod
    def from_rows(cls, rows: list[tuple]) -> OrderSummary:
        if not rows:
            raise LookupError("no such order for this user")
        first = rows[0]
        total = sum((Decimal(r[8]) * r[7] for r in rows), Decimal("0"))
        return cls(order_id=first[0], status=first[2], refund_status=first[4], total_rupees=total,
                   items=[f"{r[5]} x{r[7]}" for r in rows])


governed = Governed(Warehouse())


@cached(ttl_s=300)
def order_summary(order_id: str, *, actor: User) -> OrderSummary:
    rows = governed.query("order_summary_v1", order_id=order_id, as_user=actor, limit=50)
    return OrderSummary.from_rows(rows)


def main(argv: list[str] | None = None) -> int:
    rep = User("rep:asha", "support_rep", frozenset({"C-1001", "C-1002", "C-1003"}))
    print(rule("a few narrow queries instead of raw SQL"))
    for _ in range(50):                                   # an agent asking the same thing every turn
        summary = order_summary("ORD-5001", actor=rep)
    print(f"  50 lookups of ORD-5001  -> {governed.warehouse.queries} warehouse query; "
          f"{summary.order_id} {summary.status}, {money(summary.total_rupees)}, items {summary.items}")
    try:
        order_summary("ORD-5012", actor=rep)              # not one of this rep's customers
    except LookupError as e:
        print(c(f"  ORD-5012 as rep:asha     -> {e} (the governed view filters it out)", "yellow"))
    try:
        governed.query("SELECT * FROM orders", as_user=rep, limit=10**6)
    except PermissionError as e:
        print(c(f"  raw SQL                  -> refused: {e}", "yellow"))
    print(f"  warehouse queries in total: {governed.warehouse.queries}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
