import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

# Tests never touch the developer's traces, kill switch or store version.
os.environ.setdefault("STORE_TODAY", "2026-12-15")


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACE_DIR", str(tmp_path / "traces"))
    monkeypatch.setenv("STORE_API_VERSION", "1")
    monkeypatch.setenv("AGENT_KILL_SWITCH", "0")
    monkeypatch.setenv("LLM_MAX_RETRIES", "0")


@pytest.fixture
def cases():
    from refund_agent import evals

    return evals.load_cases()
