"""Slide 13, orchestrator + workers: shorter wall-clock; tokens multiply with the fan-out.

    parts = await asyncio.gather(*(work(t) for t in tasks))
    return merge(parts)       # tokens x len(tasks)

The orchestrator splits the morning queue into tickets, workers run the bounded agent on each
in parallel, and the results are merged into one summary.
Run: python examples/patterns/orchestrator.py   (--offline: no model)
"""

from __future__ import annotations

import sys
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(EXAMPLES), str(EXAMPLES.parent / "src")]

import asyncio  # noqa: E402
import os  # noqa: E402
import time  # noqa: E402
from collections import Counter  # noqa: E402
from typing import Any  # noqa: E402

from _offline import chat_for  # noqa: E402

from refund_agent import agent, evals  # noqa: E402
from refund_agent.contracts import Decision, Ticket  # noqa: E402
from refund_agent.ui import rule  # noqa: E402


async def work(t: Ticket, rt: agent.Runtime) -> tuple[Decision, int]:
    decision, tracer = await asyncio.to_thread(agent.handle, t, rt)
    totals = tracer.totals()
    return decision, totals["tokens_in"] + totals["tokens_out"]


def merge(parts: list[tuple[Decision, int]]) -> dict[str, Any]:
    return {"by_outcome": dict(Counter(d.outcome for d, _ in parts)), "tokens": sum(t for _, t in parts)}


async def orchestrate(tasks: list[Ticket], rt: agent.Runtime) -> dict[str, Any]:
    parts = await asyncio.gather(*(work(t, rt) for t in tasks))
    return merge(parts)       # tokens x len(tasks)


API_LATENCY_MS = "250"   # each ticket reads the order and the customer from the customer's APIs


def main(argv: list[str] | None = None) -> int:
    chat = chat_for("--offline" in (argv if argv is not None else sys.argv[1:]))
    tasks = [evals.ticket_for(c) for c in evals.load_cases()]
    previous = os.environ.get("STORE_LATENCY_MS")
    os.environ["STORE_LATENCY_MS"] = API_LATENCY_MS
    try:
        return run(tasks, chat)
    finally:
        if previous is None:
            os.environ.pop("STORE_LATENCY_MS", None)
        else:
            os.environ["STORE_LATENCY_MS"] = previous


def run(tasks: list[Ticket], chat: Any) -> int:
    print(rule(f"orchestrator + workers: {len(tasks)} tickets, {API_LATENCY_MS} ms per API read"))
    started = time.perf_counter()
    serial = [asyncio.run(work(t, agent.Runtime(chat=chat))) for t in tasks]
    serial_s = time.perf_counter() - started
    started = time.perf_counter()
    merged = asyncio.run(orchestrate(tasks, agent.Runtime(chat=chat)))
    parallel_s = time.perf_counter() - started
    print(f"  one at a time   {serial_s:6.2f}s   tokens {merge(serial)['tokens']:,}")
    print(f"  fanned out      {parallel_s:6.2f}s   tokens {merged['tokens']:,}   (same tokens, less waiting)")
    print(f"  merged          {merged['by_outcome']}")
    print("  the waits on the customer's APIs overlap; a local Ollama still serves one model call at a time,")
    print("  so against a provider that runs calls in parallel the saving is larger")
    return 0


if __name__ == "__main__":
    sys.exit(main())
