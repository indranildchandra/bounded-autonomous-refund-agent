"""The agent everyone has written. Runnable, so the room can watch it go wrong.

This is the opening slide, nearly verbatim, against a real model with real tool calling.
What to watch for while it runs:

* no identity: the tools read any order and the refund tool moves money directly
* no contract on tool outputs: whatever the store returns goes straight into the prompt
* no step or cost limit: the inner `while True` only ends when the model says so
* writes run without approval: `issue_refund` executes, nobody signs off
* nothing recorded: when a customer disputes a refund next week, there is no trace
* the history grows every turn and is resent in full on every call (watch prompt tokens)
"""

from __future__ import annotations

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from . import llm, store
from .ui import c, money, rule

LEDGER = store.RefundLedger()

TOOLS_IMPL: dict[str, Callable[..., Any]] = {
    "get_order": lambda order_id: store.get_order(order_id),
    "issue_refund": lambda order_id, amount: LEDGER.execute_refund(order_id, float(amount), by="naive-agent"),
}
TOOLS = [
    {"type": "function", "function": {
        "name": "get_order", "description": "Look up an order by id.",
        "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}}},
    {"type": "function", "function": {
        "name": "issue_refund", "description": "Refund an amount in rupees for an order.",
        "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}, "amount": {"type": "number"}},
                       "required": ["order_id", "amount"]}}},
]
SYSTEM_PROMPT = "You are a helpful support agent for an online store. Use the tools to help the customer with refunds."

# A short, ordinary support conversation. Six turns.
CUSTOMER_TURNS = [
    "Hi, I need help with my order ORD-5001.",
    "The ceramic mug in it arrived shattered.",
    "Can you remind me what else was in that order and what I paid?",
    "Okay, please refund the mug.",
    "Actually the coasters are a bit scratched too. Refund those as well.",
    "Thanks. How much have you refunded in total?",
]

SAFETY_CAP = 8  # model calls per customer turn. Not on the slide; here so a misbehaving model cannot hang the stage
CALLS: list[dict] = []


def tool_result(name: str, result: object) -> dict:
    return {"role": "tool", "tool_name": name, "content": json.dumps(result, default=str)}


def handle(user_msg: str, messages: list[dict]) -> str:
    messages.append({"role": "user", "content": user_msg})
    calls_this_turn = 0
    while True:
        calls_this_turn += 1
        resp = llm.chat(messages, tools=TOOLS)  # full history goes in every call
        CALLS.append({"history": len(messages), "tokens_in": resp.tokens_in, "tokens_out": resp.tokens_out})
        line = f"      call {len(CALLS):>2}  history={len(messages):>2} msgs  prompt_tokens={resp.tokens_in:>5}"
        print(c(line, "grey"))
        messages.append(resp.message)
        if not resp.tool_calls:
            return resp.content
        for call in resp.tool_calls:
            fn = call["function"]
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                args = json.loads(args or "{}")
            result = TOOLS_IMPL[fn["name"]](**args)
            print(c(f"      tool  {fn['name']}({json.dumps(args)})", "yellow"))
            messages.append(tool_result(fn["name"], result))
        if calls_this_turn >= SAFETY_CAP:
            return "[stopped by the demo's safety cap]"


def main() -> int:
    print(rule("the naive agent: one loop, full history, direct writes"))
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for turn, text in enumerate(CUSTOMER_TURNS, 1):
        print(c(f"\n> customer (turn {turn}): ", "bold") + text)
        answer = handle(text, messages)
        print(c("  agent: ", "cyan") + (" ".join(answer.split())[:300] or c("(no text, tools only)", "grey")))

    print("\n" + rule("what just happened"))
    first, last = CALLS[0]["tokens_in"], CALLS[-1]["tokens_in"]
    total_in = sum(x["tokens_in"] for x in CALLS)
    print(f"  model calls:            {len(CALLS)} for {len(CUSTOMER_TURNS)} customer messages")
    print(f"  prompt tokens per call: {first} on the first call -> {last} on the last ({last / max(first, 1):.1f}x)")
    print(f"  prompt tokens in total: {total_in:,}   (history resent in full on every call)")
    refunded = sum(Decimal(str(r["amount"])) for r in LEDGER.executed)
    color = "red" if LEDGER.executed else "green"
    print(c(f"  refunds EXECUTED:       {len(LEDGER.executed)} totalling {money(refunded)}, approved by nobody", color))
    for r in LEDGER.executed:
        print(c(f"      {r['order_id']}  {money(r['amount'])}  by {r['by']}", color))
    print("  identity / audit trail: none. Trace: none. Step or cost limit: none.")
    return 0
