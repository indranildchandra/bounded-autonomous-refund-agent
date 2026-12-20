"""Guardrails that hold regardless of what the model does: budgets, step limits, a circuit
breaker on the model, and a kill switch. Each one ends in the same deterministic fallback:
hand the ticket to a person, with the reason recorded.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Any, TypeVar

from .config import settings

R = TypeVar("R")


class GuardrailTripped(RuntimeError):
    reason_code = "guardrail_tripped"


class BudgetExceeded(GuardrailTripped):
    reason_code = "budget_exceeded"


class StepLimitExceeded(GuardrailTripped):
    reason_code = "step_limit_exceeded"


class CircuitOpen(GuardrailTripped):
    reason_code = "llm_circuit_open"


def kill_switch_engaged() -> bool:
    """AGENT_KILL_SWITCH=1 or a .killswitch file in the repo root. Checked before every task."""
    return settings().kill_switch


@dataclass
class Budget:
    """Per-task caps. Checked before each model call (estimate) and after it (actual)."""

    max_tokens: int
    max_cost_usd: float
    max_steps: int
    tokens: int = 0
    cost_usd: float = 0.0
    steps: int = 0

    @classmethod
    def from_settings(cls) -> Budget:
        s = settings()
        return cls(s.max_tokens_per_task, s.max_cost_per_task_usd, s.max_steps)

    def step(self, name: str) -> None:
        self.steps += 1
        if self.steps > self.max_steps:
            raise StepLimitExceeded(f"step {self.steps} ({name}) exceeds the limit of {self.max_steps}")

    def before_llm_call(self, estimated_tokens: int) -> None:
        if self.tokens + estimated_tokens > self.max_tokens:
            raise BudgetExceeded(
                f"~{estimated_tokens} more tokens would exceed the task budget "
                f"({self.tokens} used of {self.max_tokens})"
            )

    def charge(self, tokens: int, cost_usd: float) -> None:
        self.tokens += tokens
        self.cost_usd += cost_usd
        if self.tokens > self.max_tokens or self.cost_usd > self.max_cost_usd:
            raise BudgetExceeded(
                f"task spent {self.tokens} tokens / ${self.cost_usd:.4f}, "
                f"over the cap of {self.max_tokens} tokens / ${self.max_cost_usd}"
            )


def guarded(
    *, max_steps: int, max_cost_usd: float, timeout_s: float, fallback: Callable[[Any, str], R],
    max_tokens: int | None = None,
) -> Callable[[Callable[..., R]], Callable[[Any], R]]:
    """Run an agent entry point under hard limits, with a deterministic fallback.

    The wrapped function receives a fresh `budget` (steps, tokens, cost). Kill switch, timeout,
    a tripped guardrail or any unexpected error all end in `fallback(request, reason_code)`.
    A timed-out run is abandoned, not killed (Python cannot stop a thread): it finishes in a daemon
    thread and its result is discarded. That is safe here because writes are idempotent proposals.
    """

    def decorate(fn: Callable[..., R]) -> Callable[[Any], R]:
        @wraps(fn)
        def run(request: Any) -> R:
            if kill_switch_engaged():
                return fallback(request, "kill_switch_engaged")
            budget = Budget(max_tokens or settings().max_tokens_per_task, max_cost_usd, max_steps)
            outcome: dict[str, Any] = {}

            def target() -> None:
                try:
                    outcome["value"] = fn(request, budget=budget)
                except BaseException as e:  # handed to the caller's thread below
                    outcome["error"] = e

            worker = threading.Thread(target=target, name=f"guarded-{fn.__name__}", daemon=True)
            worker.start()
            worker.join(timeout_s)
            if worker.is_alive():
                return fallback(request, "timeout")
            error = outcome.get("error")
            if isinstance(error, GuardrailTripped):
                return fallback(request, error.reason_code)
            if isinstance(error, Exception):  # any failure goes to a person, never to the customer
                return fallback(request, "unexpected_error")
            if error is not None:
                raise error
            return outcome["value"]

        return run

    return decorate


class CircuitBreaker:
    """Shared across tasks: after N consecutive model failures, stop calling it for a cooldown.

    While open, tasks fail fast into the deterministic fallback instead of each one waiting
    out its own timeouts and retries against a provider that is already down.
    """

    def __init__(self, threshold: int | None = None, cooldown_s: float | None = None) -> None:
        s = settings()
        self.threshold = threshold or s.breaker_threshold
        self.cooldown_s = cooldown_s if cooldown_s is not None else s.breaker_cooldown_s
        self.failures = 0
        self.opened_at: float | None = None
        self._lock = threading.Lock()

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        return "half_open" if time.monotonic() - self.opened_at >= self.cooldown_s else "open"

    def before_call(self) -> None:
        with self._lock:
            if self.state == "open":
                raise CircuitOpen(f"model circuit open after {self.failures} consecutive failures")

    def record_success(self) -> None:
        with self._lock:
            self.failures, self.opened_at = 0, None

    def record_failure(self) -> None:
        with self._lock:
            self.failures += 1
            if self.failures >= self.threshold:
                self.opened_at = time.monotonic()
