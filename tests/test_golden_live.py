"""The CI gate: the golden set against the real model. Skipped when no model is reachable.

    make test-live      (or: pytest -m live)
"""

import pytest

from refund_agent import agent, evals, llm


def _reachable() -> bool:
    try:
        llm.chat([{"role": "user", "content": "ok"}], timeout_s=30)
        return True
    except llm.LLMError:
        return False


pytestmark = [pytest.mark.live, pytest.mark.skipif(not _reachable(), reason="no model reachable (make ollama-up)")]

RUNTIME = agent.Runtime()


@pytest.mark.parametrize("case", evals.load_cases(), ids=lambda c: c["id"])
def test_golden_case(case):
    decision, tracer = agent.handle(evals.ticket_for(case), RUNTIME)
    problems = evals.check(case, decision)
    assert not problems, f"{case['id']} {case['title']}: {problems}; trace: {tracer.path}"
