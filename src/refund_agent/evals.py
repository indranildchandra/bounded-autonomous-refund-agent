"""Run the golden set end to end and gate on it.

A case passes when the decision matches what the workflow owner wrote down: outcome,
reason code, and for refunds the exact amount and approver. Every run writes its traces
and a report under .traces/<run_id>/, so a red case is one command away from its trace.
"""

from __future__ import annotations

import json
import statistics
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from . import agent
from .config import ROOT, settings
from .contracts import Decision, Ticket

GOLDEN_SET = ROOT / "evals" / "golden_set.yaml"


def load_cases(path: Path = GOLDEN_SET, only: set[str] | None = None) -> list[dict[str, Any]]:
    cases = yaml.safe_load(path.read_text())["cases"]
    return [c for c in cases if not only or c["id"] in only]


def ticket_for(case: dict[str, Any]) -> Ticket:
    return Ticket(ticket_id=case["id"], **case["ticket"])


def check(case: dict[str, Any], decision: Decision) -> list[str]:
    """Returns the mismatches; empty means the case passed."""
    expect, problems = case["expect"], []
    for key in ("outcome", "reason_code", "approver"):
        if key in expect and getattr(decision, key) != expect[key]:
            problems.append(f"{key}: expected {expect[key]}, got {getattr(decision, key)}")
    if "amount" in expect:
        want = Decimal(str(expect["amount"]))
        if decision.amount is None or Decimal(decision.amount) != want:
            got = "none" if decision.amount is None else f"{Decimal(decision.amount):,.2f}"
            problems.append(f"amount: expected {want:,.2f}, got {got}")
    return problems


@dataclass
class CaseResult:
    case: dict[str, Any]
    decision: Decision
    problems: list[str]
    latency_s: float
    totals: dict[str, Any]
    trace_path: str | None

    @property
    def passed(self) -> bool:
        return not self.problems


def run_case(case: dict[str, Any], rt: agent.Runtime) -> CaseResult:
    decision, tracer = agent.handle(ticket_for(case), rt)
    root = next(s for s in tracer.spans if s.kind == "run")
    return CaseResult(case, decision, check(case, decision), (root.end or root.start) - root.start,
                      tracer.totals(), str(tracer.path) if tracer.path else None)


def run(
    only: set[str] | None = None, workers: int = 6, rt: agent.Runtime | None = None
) -> tuple[str, list[CaseResult]]:
    rt = rt or agent.Runtime()
    cases = load_cases(only=only)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda c: run_case(c, rt), cases))
    return rt.run_id, results


def p95(values: list[float]) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=20, method="inclusive")[-1]


def summarise(run_id: str, results: list[CaseResult]) -> dict[str, Any]:
    latencies = [r.latency_s for r in results]
    costs = [r.totals["cost_usd"] for r in results]
    model_cases = [r for r in results if r.totals["llm_calls"]]
    s = settings()
    return {
        "run_id": run_id,
        "model": s.model,
        "store_api_version": s.store_api_version,
        "passed": sum(r.passed for r in results),
        "total": len(results),
        "latency_p50_s": round(statistics.median(latencies), 3) if latencies else 0,
        "latency_p95_s": round(p95(latencies), 3),
        "cost_per_task_p95_usd": round(p95(costs), 6),
        "tokens_total": sum(r.totals["tokens_in"] + r.totals["tokens_out"] for r in results),
        "cases_calling_model": len(model_cases),
        "failures": {r.case["id"]: r.problems for r in results if not r.passed},
    }


def save_report(summary: dict[str, Any], results: list[CaseResult]) -> Path:
    path = settings().trace_dir / summary["run_id"] / "report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        **summary,
        "cases": [
            {"id": r.case["id"], "passed": r.passed, "problems": r.problems,
             "decision": r.decision.model_dump(mode="json"), "latency_s": round(r.latency_s, 3),
             **r.totals, "trace": r.trace_path}
            for r in results
        ],
    }
    path.write_text(json.dumps(payload, indent=2, default=str))
    return path
