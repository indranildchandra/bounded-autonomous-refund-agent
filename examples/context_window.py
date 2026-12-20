"""Slide 4 (n squared): carry state, not the transcript.

    context = [system_prompt, summary_of(messages[:-6]), *messages[-6:]]   # bounded on every call

Resending the whole history makes call t cost about t * k tokens, so n turns cost about
k * n^2 / 2. Keeping the last few turns plus a structured summary of the rest keeps every call
the same size. Run: python examples/context_window.py   (no model needed)
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from refund_agent.ui import c, rule

Message = dict[str, Any]
KEEP = 6  # recent turns kept verbatim


PROBLEMS = re.compile(r"broken|shattered|cracked|damaged|scratched|missing|late|never arrived", re.I)


def summary_of(messages: list[Message]) -> Message:
    """Older turns as structured state: what the conversation established, not what was said.

    Every field is a set or a single latest value, so the summary stays the same size however
    long the conversation gets.
    """
    orders: set[str] = set()
    problems: set[str] = set()
    last_tool_result = None
    for m in messages:
        text = str(m.get("content", ""))
        orders.update(re.findall(r"ORD-\d+", text))
        if m["role"] == "user":
            problems.update(p.lower() for p in PROBLEMS.findall(text))
        if m["role"] == "tool":
            last_tool_result = text[:120]
    state = {"turns_summarised": len(messages), "orders": sorted(orders), "problems": sorted(problems),
             "last_tool_result": last_tool_result}
    return {"role": "system", "content": "Conversation state so far: " + json.dumps(state)}


def bounded_context(system_prompt: Message, messages: list[Message]) -> list[Message]:
    context = [system_prompt, summary_of(messages[:-6]), *messages[-6:]]   # bounded on every call
    return context


def tokens(messages: list[Message]) -> int:
    """Rough token estimate (4 characters per token); enough to compare shapes."""
    return sum(len(json.dumps(m)) for m in messages) // 4


def conversation(turns: int) -> list[Message]:
    """A long support conversation: a customer turn, a tool result, an agent reply, repeated."""
    msgs: list[Message] = []
    for t in range(1, turns + 1):
        msgs.append({"role": "user", "content": f"Turn {t}: about order ORD-5001, the mug arrived shattered and "
                                                  "the coasters are scratched. What can you do about it today?"})
        msgs.append({"role": "tool", "content": f'{{"order_id": "ORD-5001", "status": "delivered", "turn": {t}}}'})
        msgs.append({"role": "assistant", "content": "I have checked the order and raised it with the team. "
                                                       "Is there anything else about this order I can help with?"})
    return msgs


def main(argv: list[str] | None = None) -> int:
    system = {"role": "system", "content": "You are the refund desk of an online store." * 3}
    turns = 20
    msgs = conversation(turns)
    print(rule("carry state, not the transcript"))
    print(f"  {'turn':>4}  {'full history':>14}  {'bounded':>9}  {'full, total so far':>20}  {'bounded, total':>15}")
    full_total = bounded_total = 0
    for t in range(1, turns + 1):
        history = msgs[: t * 3]
        full = tokens([system, *history])
        bounded = tokens(bounded_context(system, history))
        full_total += full
        bounded_total += bounded
        if t in (1, 2, 5, 10, 15, 20):
            print(f"  {t:>4}  {full:>14,}  {bounded:>9,}  {full_total:>20,}  {bounded_total:>15,}")
    print(rule())
    print(c(f"  after {turns} turns: {full_total:,} tokens with the full transcript, {bounded_total:,} bounded "
            f"({full_total / bounded_total:.1f}x)", "bold"))
    print("  the full transcript grows with the square of the conversation; the bounded context stays flat")
    print(c("  (estimated at 4 characters per token; prompt caching lowers the price, not the size or the latency)",
            "grey"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
