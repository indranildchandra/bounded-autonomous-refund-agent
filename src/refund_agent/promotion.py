"""Promote a model or prompt only through the golden set.

    refund-agent promote --model gemma4:e4b            (make promote MODEL=gemma4:e4b)
    refund-agent promote --prompt prompts/classify@v2  (make promote PROMPT=prompts/classify@v2)

Runs the golden set `repeat` times with the candidate in place of the pin. If every run meets
the step's promote_if gate (gateway.yaml), the pin is rewritten; otherwise nothing changes.
"""

from __future__ import annotations

import json
import os
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from . import agent, evals, gateway
from .config import settings


@dataclass
class Outcome:
    candidate: str
    pass_rates: list[float]
    promoted: bool
    reason: str


@contextmanager
def _candidate_env(model: str | None, digest: str | None, prompt_ref: str | None) -> Iterator[None]:
    updates = {"LLM_MODEL": model, "LLM_MODEL_DIGEST": digest, "PROMPT_REF_OVERRIDE": prompt_ref}
    old = {k: os.environ.get(k) for k in updates}
    os.environ.update({k: v for k, v in updates.items() if v})
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def local_digest(model: str) -> str | None:
    """Digest prefix of a model pulled into the local Ollama, for pinning."""
    s = settings()
    if s.base_url.startswith("https://"):
        return None
    with urllib.request.urlopen(f"{s.base_url}/api/tags", timeout=5) as response:
        tags = {m["name"]: m["digest"] for m in json.load(response)["models"]}
    digest = tags.get(model) or tags.get(f"{model}:latest")
    return digest[:12] if digest else None


def promote(
    *, model: str | None = None, digest: str | None = None, prompt_ref: str | None = None, repeat: int = 3,
    step_name: str = "refund-classifier", runtime: Callable[[], agent.Runtime] = agent.Runtime,
) -> Outcome:
    if not model and not prompt_ref:
        raise ValueError("give a candidate model, a candidate prompt, or both")
    if repeat < 1:
        raise ValueError("the golden set must run at least once before a promotion")
    pinned = gateway.step(step_name)
    if model and not digest:
        digest = local_digest(model)
        if digest is None and not settings().base_url.startswith("https://"):
            raise ValueError(f"{model} is not pulled into the local Ollama (ollama pull {model}), so it has no digest")
    model_ref = None
    if model:
        model_ref = f"{pinned.provider}/{model}@{digest}" if digest else f"{pinned.provider}/{model}"
    parts = [f"model {model_ref}" if model_ref else "", f"prompt {prompt_ref}" if prompt_ref else ""]
    candidate = ", ".join(x for x in parts if x)
    rates = []
    with _candidate_env(model, digest, prompt_ref):
        for _ in range(repeat):
            _, results = evals.run(rt=runtime())
            rates.append(sum(r.passed for r in results) / len(results))
    if not all(pinned.gate_passes(rate) for rate in rates):
        return Outcome(candidate, rates, False, f"gate not met ({pinned.promote_if}); pin unchanged")
    gateway.pin(step_name, model_ref=model_ref, prompt_ref=prompt_ref)
    return Outcome(candidate, rates, True, f"gate met on {repeat}/{repeat} runs; gateway.yaml updated")
