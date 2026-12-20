"""A stand-in model for offline tests: replies with the golden set's label for the ticket."""

from __future__ import annotations

import json

from refund_agent.llm import LLMError, Reply


class LabelModel:
    """Returns the labelled classification for whichever golden case the prompt belongs to."""

    def __init__(self, cases: list[dict]) -> None:
        self.by_message = {c["ticket"]["message"]: c.get("label") for c in cases}
        self.calls = 0

    def __call__(self, messages, schema=None, tools=None, **_) -> Reply:
        self.calls += 1
        prompt = messages[1]["content"]
        label = next(lab for msg, lab in self.by_message.items() if msg in prompt)
        body = {**label, "rationale": "label from the golden set"}
        return Reply(json.dumps(body), [], {"role": "assistant", "content": json.dumps(body)}, "fake", 300, 40, 0.01)


class ScriptedModel:
    """Replies with each scripted item in turn; an Exception item is raised instead."""

    def __init__(self, *script) -> None:
        self.script, self.calls = list(script), 0

    def __call__(self, messages, schema=None, tools=None, **_) -> Reply:
        self.calls += 1
        item = self.script[min(self.calls, len(self.script)) - 1]
        if isinstance(item, Exception):
            raise item
        content = item if isinstance(item, str) else json.dumps(item)
        return Reply(content, [], {"role": "assistant", "content": content}, "scripted", 300, 40, 0.01)


class DownModel:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, *a, **k) -> Reply:
        self.calls += 1
        raise LLMError("TimeoutError calling https://ollama.com: timed out")
