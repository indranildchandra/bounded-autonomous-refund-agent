"""Traces per run: one JSONL line per span. Tool calls, model calls, tokens, latency, cost.

No collector, no SDK. Span fields follow the spirit of the OpenTelemetry GenAI conventions
(model, input/output tokens) so the same records can be shipped to a real backend later.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def new_run_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]


@dataclass
class Span:
    span_id: str
    parent_id: str | None
    kind: str  # run | step | tool | llm | policy | guardrail
    name: str
    start: float
    attrs: dict[str, Any] = field(default_factory=dict)
    status: str = "ok"
    error: str | None = None
    end: float | None = None

    def set(self, **attrs: Any) -> None:
        self.attrs.update(attrs)

    def fail(self, error: str, status: str = "error") -> None:
        self.status, self.error = status, error


class Tracer:
    def __init__(self, run_id: str, task_id: str, trace_dir: Path | None) -> None:
        self.run_id, self.task_id = run_id, task_id
        self.path = (trace_dir / run_id / f"{task_id}.jsonl") if trace_dir else None
        self.spans: list[Span] = []
        self._stack: list[Span] = []
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text("")

    @contextmanager
    def span(self, kind: str, name: str, **attrs: Any) -> Iterator[Span]:
        span = Span(
            span_id=uuid.uuid4().hex[:8],
            parent_id=self._stack[-1].span_id if self._stack else None,
            kind=kind,
            name=name,
            start=time.time(),
            attrs=dict(attrs),
        )
        self._stack.append(span)
        try:
            yield span
        except BaseException as e:
            if span.status == "ok":
                span.fail(f"{type(e).__name__}: {e}")
            raise
        finally:
            span.end = time.time()
            self._stack.pop()
            self.spans.append(span)
            self._write(span)

    def record(self, name: str, **attrs: Any) -> None:
        """A one-line trace record of something that already happened (a model reply, a decision)."""
        with self.span("event", name, **attrs):
            pass

    def current(self) -> Span:
        return self._stack[-1]

    def _write(self, span: Span) -> None:
        if not self.path:
            return
        record = {
            "run_id": self.run_id,
            "task_id": self.task_id,
            "span_id": span.span_id,
            "parent_id": span.parent_id,
            "kind": span.kind,
            "name": span.name,
            "status": span.status,
            "error": span.error,
            "start": span.start,
            "duration_ms": round(((span.end or span.start) - span.start) * 1000, 1),
            "attrs": span.attrs,
        }
        with self.path.open("a") as f:
            f.write(json.dumps(record, default=str) + "\n")

    # Roll-ups used by the eval report
    def totals(self) -> dict[str, Any]:
        llm = [s for s in self.spans if s.kind == "llm"]
        return {
            "llm_calls": len(llm),
            "tokens_in": sum(s.attrs.get("tokens_in", 0) for s in llm),
            "tokens_out": sum(s.attrs.get("tokens_out", 0) for s in llm),
            "cost_usd": sum(s.attrs.get("cost_usd", 0.0) for s in llm),
            "tool_calls": sum(1 for s in self.spans if s.kind == "tool"),
        }
