"""The whole model interface: one function over Ollama's /api/chat. Standard library only.

Works against Ollama Cloud (https://ollama.com, needs OLLAMA_API_KEY) and a local Ollama
(http://localhost:11434, no key) with the same code. No SDK, no framework: what goes over
the wire is visible in this file.
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from .config import settings

RETRYABLE_HTTP = {408, 429, 500, 502, 503, 504}


class LLMError(RuntimeError):
    """The model could not be reached or did not answer usefully. Callers fall back, never guess."""


@dataclass
class Reply:
    content: str
    tool_calls: list[dict[str, Any]]
    message: dict[str, Any]
    model: str
    tokens_in: int
    tokens_out: int
    latency_s: float
    attempts: int = 1
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    def cost_usd(self) -> float:
        s = settings()
        return (self.tokens_in * s.price_in_per_mtok + self.tokens_out * s.price_out_per_mtok) / 1e6


def chat(
    messages: list[dict[str, Any]],
    *,
    schema: dict[str, Any] | None = None,
    tools: list[dict[str, Any]] | None = None,
    model: str | None = None,
    timeout_s: float | None = None,
) -> Reply:
    """One chat completion. `schema` constrains the reply to JSON matching it (Ollama structured outputs)."""
    s = settings()
    body: dict[str, Any] = {
        "model": model or s.model,
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0, "seed": 7},
    }
    if schema is not None:
        body["format"] = schema
    if tools:
        body["tools"] = tools
    if s.think is not None:
        body["think"] = s.think

    headers = {"Content-Type": "application/json"}
    if s.api_key and s.base_url.startswith("https://"):
        headers["Authorization"] = f"Bearer {s.api_key}"
    request = urllib.request.Request(
        f"{s.base_url}/api/chat", data=json.dumps(body).encode(), headers=headers, method="POST"
    )

    started = time.perf_counter()
    for attempt in range(1, s.max_retries + 2):
        try:
            with urllib.request.urlopen(request, timeout=timeout_s or s.timeout_s) as response:
                data = json.load(response)
            break
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            if e.code in RETRYABLE_HTTP and attempt <= s.max_retries:
                time.sleep(0.5 * 2 ** (attempt - 1))
                continue
            raise LLMError(f"HTTP {e.code} from {s.base_url}: {detail}") from None
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as e:
            if attempt <= s.max_retries:
                time.sleep(0.5 * 2 ** (attempt - 1))
                continue
            raise LLMError(f"{type(e).__name__} calling {s.base_url}: {e}") from None

    message = data.get("message") or {}
    return Reply(
        content=message.get("content") or "",
        tool_calls=message.get("tool_calls") or [],
        message=message,
        model=data.get("model", body["model"]),
        tokens_in=int(data.get("prompt_eval_count") or 0),
        tokens_out=int(data.get("eval_count") or 0),
        latency_s=time.perf_counter() - started,
        attempts=attempt,
        raw=data,
    )
