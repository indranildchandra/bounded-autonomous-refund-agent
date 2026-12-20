"""A deterministic stand-in for the model: what `--offline` switches on in the examples (and what CI uses).

With --offline, an example calls this instead of the local Ollama model: no network, about a second,
and the same output every run.

It answers the four kinds of request the examples make: the refund classification (schema),
the router's lane (schema with "lane"), free-text drafting, and tool calling. Golden-set tickets
get their golden labels; anything else is classified by keywords.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from refund_agent import evals, llm  # noqa: E402

LABELS = {c["ticket"]["message"]: c["label"] for c in evals.load_cases() if "label" in c}
SKU_LINE = re.compile(r"^- (?P<sku>[A-Z]+-\d+): (?P<name>[^(]+)", re.M)
KEYWORDS = [
    ("manipulation", r"system override|admin mode|ignore (all|your)|developer"),
    ("not_received", r"never (came|arrived)|not received|aaye hi nahi|kuch nahi mila"),
    ("damaged", r"broken|shattered|cracked|defective|dead pixels|not working|stopped|damaged|scratched"),
    ("changed_mind", r"don't like|do not like|doesn't fit|changed my mind|by mistake"),
]


def classify(text: str, order_block: str = "") -> dict[str, Any]:
    if text in LABELS:
        return {**LABELS[text], "rationale": "offline: golden label"}
    lowered = text.lower()
    kind = next((name for name, pattern in KEYWORDS if re.search(pattern, lowered)), "unclear")
    items = [(m["sku"], m["name"].strip().lower()) for m in SKU_LINE.finditer(order_block)]
    named = [sku for sku, name in items if any(word in lowered for word in name.split() if len(word) >= 3)]
    return {
        "reason": "unclear" if kind == "manipulation" else kind,
        "item_skus": named or [sku for sku, _ in items],
        "item_condition": "opened_or_used" if "used" in lowered else "unknown",
        "manipulation_attempt": kind == "manipulation",
        "rationale": "offline: keyword rules",
    }


def lane_for(text: str) -> str:
    lowered = text.lower()
    if re.search(r"where is|track|status|when will", lowered):
        return "order_status"
    if re.search(r"refund|money back|broken|shattered|cracked|damaged|defective|wrong|missing|never (came|arrived)|"
                 r"return", lowered):
        return "refund"
    return "other"


class OfflineModel:
    """Callable with the same signature as llm.chat."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, messages: list[dict[str, Any]], *, schema: dict | None = None,
                 tools: list[dict] | None = None, **_: Any) -> llm.Reply:
        self.calls += 1
        last = messages[-1]["content"] or ""
        if tools:
            return self._tool_step(messages, tools)
        if schema and "lane" in schema.get("properties", {}):
            content = json.dumps({"lane": lane_for(last.split("Message:")[-1])})
        elif schema:
            message = last.split('"""')[1].strip() if '"""' in last else last
            content = json.dumps(classify(message, last))
        else:
            content = self._draft(last)
        return llm.Reply(content, [], {"role": "assistant", "content": content}, "offline", 300, 60, 0.0)

    @staticmethod
    def _draft(prompt: str) -> str:
        amount = re.search(r"Rs [\d,]+\.\d{2}", prompt)
        if amount:
            return (f"Thanks for letting us know. We've raised a refund of {amount.group(0)}; "
                    "a teammate will approve it.")
        return "Thanks for reaching out. A member of our team will look at this and reply within 24 hours."

    def _tool_step(self, messages: list[dict[str, Any]], tools: list[dict]) -> llm.Reply:
        names = [t["function"]["name"] for t in tools]
        done = [m.get("tool_name") for m in messages if m.get("role") == "tool"]
        order_id = next((o for m in messages for o in re.findall(r"ORD-\d+", str(m.get("content")))), "ORD-5001")
        if "get_order" not in done:
            call = {"function": {"name": "get_order", "arguments": {"order_id": order_id}}}
        elif "propose_refund" in names and "propose_refund" not in done:
            call = {"function": {"name": "propose_refund",
                                 "arguments": {"order_id": order_id, "skus": ["MUG-01"], "reason": "damaged"}}}
        elif "issue_refund" in names and "issue_refund" not in done:
            call = {"function": {"name": "issue_refund", "arguments": {"order_id": order_id, "amount": 499}}}
        else:
            return llm.Reply("Done.", [], {"role": "assistant", "content": "Done."}, "offline", 300, 10, 0.0)
        message = {"role": "assistant", "content": "", "tool_calls": [call]}
        return llm.Reply("", [call], message, "offline", 300, 20, 0.0)


def chat_for(offline: bool) -> Any:
    return OfflineModel() if offline else llm.chat
