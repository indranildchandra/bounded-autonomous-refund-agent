"""Command line: doctor, ask, eval, trace, naive, guardrails, promote. See `refund-agent --help`."""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

from . import agent, evals, gateway, llm, naive, promotion, showcase, traceview
from .config import ROOT, settings
from .contracts import Ticket
from .ui import c, money, rule


def _relative(path: object) -> str:
    """Paths under the repo print relative to it: shorter, and no home directory in screenshots."""
    try:
        return str(Path(str(path)).resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def cmd_doctor(_: argparse.Namespace) -> int:
    s = settings()
    where = "Ollama Cloud" if s.base_url.startswith("https://") else "local Ollama"
    print(rule("doctor"))
    print(f"  gateway        {s.base_url}  ({where})")
    print(f"  model          {s.model}   think={s.think}")
    pin = gateway.step("refund-classifier")
    print(f"  gateway.yaml   model {pin.model_ref}, prompt {pin.prompt_ref} (sha {pin.prompt_sha()})")
    if (s.model, s.model_digest) != (pin.model, pin.digest):
        print(c(f"  override       LLM_MODEL / LLM_MODEL_DIGEST in .env or the environment replace the pin "
                f"({s.model}@{s.model_digest or 'no digest'})", "yellow"))
    if where == "Ollama Cloud":
        print(f"  api key        {'set' if s.api_key else c('MISSING: set OLLAMA_API_KEY in .env', 'red')}")
    else:
        try:
            with urllib.request.urlopen(f"{s.base_url}/api/tags", timeout=5) as r:
                tags = {m["name"]: m["digest"] for m in json.load(r)["models"]}
        except Exception as e:
            print(c(f"  server         not reachable ({e}); run: make ollama-up", "red"))
            return 1
        digest = tags.get(s.model) or tags.get(f"{s.model}:latest")
        if not digest:
            print(c("  model          not pulled; run: make ollama-up", "red"))
            return 1
        if not s.model_digest:
            print(c(f"  digest         {digest[:12]}  no digest pinned, so drift cannot be detected", "yellow"))
        elif digest.startswith(s.model_digest):
            print(f"  digest         {digest[:12]}  " + c("matches the pinned digest", "green"))
        else:
            print(f"  digest         {digest[:12]}  " +
                  c(f"DRIFT: expected {s.model_digest}. Run the golden set before trusting it.", "yellow"))
    print(f"  store api      v{s.store_api_version}   clock={s.today}")
    print(f"  guardrails     steps<={s.max_steps}  tokens<={s.max_tokens_per_task}  cost<=${s.max_cost_per_task_usd}"
          f"  breaker={s.breaker_threshold} fails  kill_switch={'ON' if s.kill_switch else 'off'}")
    started = time.perf_counter()
    try:
        reply = llm.chat([{"role": "user", "content": "Reply with JSON {\"ok\": true}"}],
                         schema={"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]})
    except llm.LLMError as e:
        print(c(f"  model call     FAILED: {e}", "red"))
        return 1
    elapsed = time.perf_counter() - started
    print(f"  model call     {c('ok', 'green')}  {elapsed:.2f}s  reply={reply.content.strip()[:40]}")
    return 0


def cmd_ask(a: argparse.Namespace) -> int:
    t = Ticket(ticket_id=a.ticket_id, customer_id=a.customer, order_id=a.order, message=a.message)
    decision, tracer = agent.handle(t)
    print(json.dumps(decision.model_dump(mode="json"), indent=2))
    print(c(f"trace: {_relative(tracer.path)}", "grey"))
    return 0


def cmd_eval(a: argparse.Namespace) -> int:
    only = set(a.cases.split(",")) if a.cases else None
    s = settings()
    worst = 0
    for i in range(a.repeat):
        started = time.perf_counter()
        run_id, results = evals.run(only=only, workers=a.workers)
        wall = time.perf_counter() - started
        summary = evals.summarise(run_id, results)
        report = evals.save_report(summary, results)
        title = f"golden set  run {run_id}  model {s.model}  order API v{s.store_api_version}"
        print(rule(title + (f"  ({i + 1}/{a.repeat})" if a.repeat > 1 else "")))
        for r in results:
            d = r.decision
            mark = c("PASS", "green", "bold") if r.passed else c("FAIL", "red", "bold")
            got = f"{d.outcome}/{d.reason_code}"
            amt = money(d.amount) if d.outcome == "propose_refund" else ""
            calls = c(f"{r.totals['llm_calls']} llm", "grey")
            print(f"  {mark}  {r.case['id']}  {r.case['title'][:38]:<38}  {got:<38} {amt:>13}"
                  f"  {calls}  {r.latency_s:5.2f}s")
            for p in r.problems:
                print(c(f"          {p}", "red"))
        passed, total = summary["passed"], summary["total"]
        color = "green" if passed == total else "red"
        print(rule())
        print(c(f"  {passed}/{total} passed", color, "bold")
              + f"   wall {wall:.1f}s   p50 {summary['latency_p50_s']}s   p95 {summary['latency_p95_s']}s"
              f"   tokens {summary['tokens_total']:,}   p95 cost/task ${summary['cost_per_task_p95_usd']:.6f}"
              f"   model called on {summary['cases_calling_model']}/{total} cases")
        if passed != total:
            first = next(iter(summary["failures"]))
            print(c(f"  inspect: make trace CASE={first}", "yellow"))
        print(c(f"  report: {_relative(report)}", "grey"))
        worst = max(worst, total - passed)
    return 1 if worst else 0


def cmd_trace(a: argparse.Namespace) -> int:
    run_id = a.run if a.run and a.run != "latest" else traceview.latest_run()
    print(traceview.render(run_id, a.case, full=a.full))
    return 0


def cmd_promote(a: argparse.Namespace) -> int:
    print(rule("promote: the golden set decides"))
    try:
        outcome = promotion.promote(model=a.model, digest=a.digest, prompt_ref=a.prompt, repeat=a.repeat)
    except (ValueError, gateway.GatewayError, OSError) as e:
        print(c(f"  cannot promote: {e}", "red"))
        return 2
    rates = "  ".join(f"{r:.0%}" for r in outcome.pass_rates)
    print(f"  candidate      {outcome.candidate}")
    print(f"  pass rates     {rates}")
    color = "green" if outcome.promoted else "red"
    print(c(f"  {'PROMOTED' if outcome.promoted else 'NOT PROMOTED'}: {outcome.reason}", color, "bold"))
    return 0 if outcome.promoted else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="refund-agent", description="A bounded refund-approval agent.")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="check the gateway, model, pinned digest and guardrail settings")

    ask = sub.add_parser("ask", help="run one ticket")
    ask.add_argument("message")
    ask.add_argument("--customer", required=True)
    ask.add_argument("--order")
    ask.add_argument("--ticket-id", default="T-ADHOC")

    ev = sub.add_parser("eval", help="run the golden set; exit 1 on any failure")
    ev.add_argument("--cases", help="comma-separated case ids, e.g. GS-01,GS-09")
    ev.add_argument("--repeat", type=int, default=1, help="run the set N times (flakiness check)")
    ev.add_argument("--workers", type=int, default=4)

    tr = sub.add_parser("trace", help="render a trace")
    tr.add_argument("--run", default="latest")
    tr.add_argument("--case", default="GS-01")
    tr.add_argument("--full", action="store_true", help="include the prompt sent to the model")

    pr = sub.add_parser("promote", help="change the pinned model or prompt only if the golden set passes")
    pr.add_argument("--model", help="candidate model tag, e.g. gemma4:e4b")
    pr.add_argument("--digest", help="digest prefix (looked up in the local Ollama when omitted)")
    pr.add_argument("--prompt", help="candidate prompt ref, e.g. prompts/classify@v2")
    pr.add_argument("--repeat", type=int, default=3)

    sub.add_parser("naive", help="run the opening-slide agent: unbounded loop, direct writes")
    sub.add_parser("guardrails", help="inject one fault per scenario and show where it is caught")

    a = p.parse_args(argv)
    handlers = {"doctor": cmd_doctor, "ask": cmd_ask, "eval": cmd_eval, "trace": cmd_trace, "promote": cmd_promote,
                "naive": lambda _: naive.main(), "guardrails": lambda _: showcase.main()}
    return handlers[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
