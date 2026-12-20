"""Slide 19: act on behalf of the user, and log every call.

    token = idp.exchange(rep.token, audience="orders-api", scope="orders:read")   # on behalf of the rep
    order = orders_api.get(order_id, token=token)                                 # the rep's permissions
    audit.log(run=run_id, actor=rep.id, agent="refund-agent", tool="get_order", args={"order_id": order_id})

The agent never holds a service account. It exchanges the signed-in rep's token for a narrow,
short-lived one for a single API, so it sees only what the rep could see, and every call is
written to an audit log. Tokens here are HMAC-signed JSON (standard library only); in production
use your IdP's OAuth 2.0 token exchange (RFC 8693). Run: python examples/token_exchange.py   (no model needed)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from refund_agent import store
from refund_agent.tracing import new_run_id
from refund_agent.ui import c, rule


class TokenError(PermissionError):
    pass


class IdP:
    """Issues and exchanges signed tokens. The demo signing key never leaves this object."""

    def __init__(self, key: bytes = b"demo-signing-key") -> None:
        self._key = key

    def _sign(self, claims: dict[str, Any]) -> str:
        body = base64.urlsafe_b64encode(json.dumps(claims, sort_keys=True).encode()).decode()
        sig = hmac.new(self._key, body.encode(), hashlib.sha256).hexdigest()
        return f"{body}.{sig}"

    def verify(self, token: str, *, audience: str, scope: str) -> dict[str, Any]:
        body, _, sig = token.partition(".")
        if not hmac.compare_digest(sig, hmac.new(self._key, body.encode(), hashlib.sha256).hexdigest()):
            raise TokenError("bad signature")
        claims = json.loads(base64.urlsafe_b64decode(body))
        if claims["exp"] < time.time():
            raise TokenError("token expired")
        if claims["aud"] != audience:
            raise TokenError(f"token is for {claims['aud']}, not {audience}")
        if scope not in claims["scope"].split():
            raise TokenError(f"token lacks {scope}")
        return claims

    def sign_in(self, user_id: str, scopes: str, customers: list[str]) -> str:
        return self._sign({"sub": user_id, "aud": "support-console", "scope": scopes,
                           "customers": customers, "exp": time.time() + 3600})

    def exchange(self, token: str, *, audience: str, scope: str, ttl_s: int = 300) -> str:
        rep = self.verify(token, audience="support-console", scope=scope)   # can only narrow, never widen
        return self._sign({"sub": rep["sub"], "act": "refund-agent", "aud": audience, "scope": scope,
                           "customers": rep["customers"], "exp": time.time() + ttl_s})


@dataclass
class OrdersApi:
    idp: IdP

    def get(self, order_id: str, *, token: str) -> dict[str, Any]:
        claims = self.idp.verify(token, audience="orders-api", scope="orders:read")
        order = store.get_order(order_id)
        if order["customer_id"] not in claims["customers"]:
            raise TokenError(f"{claims['sub']} cannot see {order_id}")
        return order


@dataclass
class Audit:
    records: list[dict[str, Any]] = field(default_factory=list)

    def log(self, **record: Any) -> None:
        self.records.append({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), **record})


@dataclass(frozen=True)
class Rep:
    id: str
    token: str


def main(argv: list[str] | None = None) -> int:
    idp, audit, run_id = IdP(), Audit(), new_run_id()
    orders_api = OrdersApi(idp)
    rep = Rep("rep:asha", idp.sign_in("rep:asha", "orders:read", ["C-1001", "C-1002"]))
    print(rule("token exchange, then an audit record"))

    for order_id in ("ORD-5001", "ORD-5012"):
        try:
            token = idp.exchange(rep.token, audience="orders-api", scope="orders:read")   # on behalf of the rep
            order = orders_api.get(order_id, token=token)                                 # the rep's permissions
            outcome = f"ok: {order['status']}"
        except TokenError as e:
            outcome = f"denied: {e}"
        audit.log(run=run_id, actor=rep.id, agent="refund-agent", tool="get_order", args={"order_id": order_id},
                  outcome=outcome)
        print(f"  get_order {order_id}   {c(outcome, 'green' if outcome.startswith('ok') else 'yellow')}")

    try:
        idp.exchange(rep.token, audience="payments-api", scope="refunds:execute")
    except TokenError as e:
        print(c(f"  refunds:execute     denied: {e} (exchange can narrow a token, never widen it)", "yellow"))
    expired = idp.exchange(rep.token, audience="orders-api", scope="orders:read", ttl_s=-1)
    try:
        orders_api.get("ORD-5001", token=expired)
    except TokenError as e:
        print(c(f"  expired token       denied: {e}", "yellow"))

    print("\n  audit log (what you hand to security):")
    for record in audit.records:
        print(c(f"    {json.dumps(record)}", "grey"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
