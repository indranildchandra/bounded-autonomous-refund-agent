"""Render a run's trace as a tree: what each tool returned, what the model said, what policy decided."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import settings
from .ui import c, money, rule

STATUS_STYLE = {"ok": "green", "error": "red", "denied": "red", "contract_violation": "red", "tripped": "yellow"}


def latest_run(trace_dir: Path | None = None) -> str:
    trace_dir = trace_dir or settings().trace_dir
    # The latest golden-set run (it has a report.json), not a one-off ask or guardrails run.
    runs = sorted((p for p in trace_dir.glob("*") if (p / "report.json").exists()), key=lambda p: p.stat().st_mtime)
    if not runs:
        raise SystemExit(f"no traces under {trace_dir}; run `make eval` first")
    return runs[-1].name


def load(run_id: str, task_id: str) -> list[dict[str, Any]]:
    path = settings().trace_dir / run_id / f"{task_id}.jsonl"
    if not path.exists():
        raise SystemExit(f"no trace {path}")
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _compact(value: Any, limit: int = 600) -> str:
    text = json.dumps(value, default=str, separators=(", ", ": "))
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _detail(span: dict[str, Any], full: bool) -> list[str]:
    a, kind, lines = span["attrs"], span["kind"], []
    if kind == "tool":
        lines.append(f"args   {_compact(a.get('args', {}))}")
        raw = a.get("raw")
        if span["name"] == "get_order" and isinstance(raw, dict):
            unit = raw.get("money_unit", "(not sent)")
            lines.append(f"raw    money_unit={unit}  currency={raw.get('currency')}  status={raw.get('status')}")
            for item in raw.get("items", []):
                price = c(f"unit_price={item['unit_price']}", "yellow", "bold")
                lines.append(f"       {item['sku']:<9} qty {item['qty']}  {price}  {item['name']}")
            if "output" in a:
                parsed = ", ".join(f"{i['sku']}={money(i['unit_price'])}" for i in a["output"]["items"])
                lines.append(f"parsed {parsed}")
        elif raw is not None:
            lines.append(f"raw    {_compact(raw, 300)}")
        if "idempotency_key" in a:
            lines.append(f"idempotency_key={a['idempotency_key']}  duplicate={a.get('duplicate')}")
        lines.append(c(f"as {a.get('agent')} on behalf of {a.get('on_behalf_of')}  scope={a.get('scope')}", "grey"))
    elif kind == "llm":
        lines.append(f"model={a.get('model')}  tokens in/out={a.get('tokens_in')}/{a.get('tokens_out')}  "
                     f"latency={a.get('latency_s')}s  cost=${a.get('cost_usd', 0):.6f}")
        if "classification" in a:
            lines.append(f"said   {_compact(a['classification'])}")
        elif a.get("response"):
            lines.append(f"said   {_compact(a['response'], 300)}")
        if full and a.get("messages"):
            for m in a["messages"]:
                lines.append(c(f"{m['role']:>9}: " + m["content"].replace("\n", " | ")[:500], "grey"))
    elif kind == "policy":
        lines.append(f"{a.get('outcome')} / {a.get('reason_code')}  rules={a.get('rules_fired')}  "
                     f"skus={a.get('affected_skus')}  amount={money(a.get('amount'))}  approver={a.get('approver')}")
    return lines


def render(run_id: str, task_id: str, full: bool = False) -> str:
    spans = load(run_id, task_id)
    children: dict[str | None, list[dict[str, Any]]] = {}
    for s in sorted(spans, key=lambda s: s["start"]):
        children.setdefault(s["parent_id"], []).append(s)
    root = children[None][0]
    a = root["attrs"]
    out = [rule(f"trace {run_id} / {task_id}")]
    out.append(f"model={a.get('model')}  store_api=v{a.get('store_api_version')}  policy={a.get('policy_version')}")
    out.append(f"ticket: {a['ticket']['message']}")
    outcome = c(f"{a.get('outcome')} / {a.get('reason_code')}", "bold")
    out.append(f"decision: {outcome}  amount={money(a.get('amount'))}  approver={a.get('approver')}  "
               f"{root['duration_ms']:.0f} ms  llm_calls={a.get('llm_calls')}  "
               f"tokens={a.get('tokens_in', 0) + a.get('tokens_out', 0)}  cost=${a.get('cost_usd', 0):.6f}")
    if a.get("fallback") or a.get("denied"):
        out.append(c(f"fallback: {a.get('fallback') or a.get('denied')}", "yellow"))

    def walk(parent: str, depth: int) -> None:
        for s in children.get(parent, []):
            status = c(s["status"], STATUS_STYLE.get(s["status"], "grey"))
            pad = "  " * depth
            out.append(f"{pad}{c(s['kind'], 'cyan'):<6} {s['name']:<16} {s['duration_ms']:>8.1f} ms  {status}"
                       + (c(f"  {s['error']}", "red") if s.get("error") else ""))
            for line in _detail(s, full):
                out.append(f"{pad}    {line}")
            walk(s["span_id"], depth + 1)

    walk(root["span_id"], 1)
    return "\n".join(out)
