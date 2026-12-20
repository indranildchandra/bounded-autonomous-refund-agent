"""Every runtime knob, read from the environment and, if present, a local .env file.

Settings are read on each call to `settings()`, so a test or a CLI flag can change an
environment variable and see the effect without reloading modules.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path = ROOT / ".env") -> None:
    """Minimal .env reader: KEY=VALUE lines, # comments. Real environment variables win."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def _flag(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


def _think(raw: str) -> bool | str | None:
    raw = raw.strip().lower()
    if raw in {"", "default", "none"}:
        return None
    if raw in {"true", "false"}:
        return raw == "true"
    return raw  # model-defined levels such as "low"


@dataclass(frozen=True)
class Settings:
    # Model gateway. The pinned tag and digest come from gateway.yaml (LLM_MODEL / LLM_MODEL_DIGEST override
    # for a one-off run): a silent model upgrade is a deploy nobody approved.
    # Default: local Ollama with gemma4:e2b. Ollama Cloud: LLM_BASE_URL=https://ollama.com + OLLAMA_API_KEY.
    base_url: str
    api_key: str | None
    model: str
    model_digest: str  # expected digest prefix of a local model; drift is checked by `doctor`
    think: bool | str | None
    timeout_s: float
    max_retries: int
    # Illustrative token prices (USD per million). Ollama Cloud bills by plan; set these to your contract.
    price_in_per_mtok: float
    price_out_per_mtok: float
    # Per-task guardrails
    max_steps: int
    max_tokens_per_task: int
    max_cost_per_task_usd: float
    breaker_threshold: int
    breaker_cooldown_s: float
    kill_switch: bool
    # Staged rollout (rollout.py)
    rollout_stage: str
    rollout_slice_reasons: frozenset[str]
    rollout_slice_max_rupees: str
    # The customer's systems (simulated)
    store_api_version: int
    store_latency_ms: int
    today: date
    # Where traces go
    trace_dir: Path


def settings() -> Settings:
    from . import gateway  # model pins live in gateway.yaml; imported here to avoid a cycle

    pin = gateway.step("refund-classifier")
    return Settings(
        base_url=os.getenv("LLM_BASE_URL", "http://localhost:11434").rstrip("/"),
        api_key=os.getenv("OLLAMA_API_KEY") or None,
        model=os.getenv("LLM_MODEL") or pin.model,
        model_digest=os.getenv("LLM_MODEL_DIGEST") or pin.digest,
        think=_think(os.getenv("LLM_THINK", "false")),
        timeout_s=float(os.getenv("LLM_TIMEOUT_S", "60")),
        max_retries=int(os.getenv("LLM_MAX_RETRIES", "2")),
        price_in_per_mtok=float(os.getenv("PRICE_IN_PER_MTOK", "0.15")),
        price_out_per_mtok=float(os.getenv("PRICE_OUT_PER_MTOK", "0.60")),
        max_steps=int(os.getenv("AGENT_MAX_STEPS", "8")),
        max_tokens_per_task=int(os.getenv("AGENT_MAX_TOKENS_PER_TASK", "6000")),
        max_cost_per_task_usd=float(os.getenv("AGENT_MAX_COST_PER_TASK_USD", "0.01")),
        breaker_threshold=int(os.getenv("AGENT_BREAKER_THRESHOLD", "3")),
        breaker_cooldown_s=float(os.getenv("AGENT_BREAKER_COOLDOWN_S", "30")),
        kill_switch=_flag("AGENT_KILL_SWITCH") or (ROOT / ".killswitch").exists(),
        rollout_stage=os.getenv("ROLLOUT_STAGE", "approve"),
        rollout_slice_reasons=frozenset(r.strip() for r in os.getenv("ROLLOUT_SLICE_REASONS", "damaged").split(",")),
        rollout_slice_max_rupees=os.getenv("ROLLOUT_SLICE_MAX_RUPEES", "1000"),
        store_api_version=int(os.getenv("STORE_API_VERSION", "1")),
        store_latency_ms=int(os.getenv("STORE_LATENCY_MS", "0")),
        today=date.fromisoformat(os.getenv("STORE_TODAY", "2026-12-15")),
        trace_dir=Path(os.getenv("TRACE_DIR", str(ROOT / ".traces"))),
    )
