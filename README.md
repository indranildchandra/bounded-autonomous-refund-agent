<div align="center">

# bounded-autonomous-refund-agent

**A refund-approval agent built as a bounded system: an explicit state machine, validated tool outputs, policy as code, a golden test set written with the workflow owner, per-run traces, and guardrails that hand failures to a person.**

*Code for a talk on taking agents from prototype to production inside a customer's stack. The decision path is plain Python; model calls go to Ollama (local or Ollama Cloud) through a ~100-line standard-library client; an optional [Parlant](https://www.parlant.io/) layer handles customer conversations.*

[![CI](https://github.com/indranildchandra/bounded-autonomous-refund-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/indranildchandra/bounded-autonomous-refund-agent/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14%20%7C%203.15-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Ollama gemma4:e2b](https://img.shields.io/badge/Ollama-gemma4%3Ae2b-000000?logo=ollama&logoColor=white)](https://ollama.com/library/gemma4:e2b)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Checked with mypy](https://www.mypy-lang.org/static/mypy_badge.svg)](https://mypy-lang.org/)
[![Slides](https://img.shields.io/badge/slides-Google%20Slides-F4B400?logo=googleslides&logoColor=white)](https://docs.google.com/presentation/d/1XfMOuODeS3sUfB-5NTH5b9XaS44zp_08thJkOXy3pTM/view)

[Slides](https://docs.google.com/presentation/d/1XfMOuODeS3sUfB-5NTH5b9XaS44zp_08thJkOXy3pTM/view) · [Overview](#overview) · [Quickstart](#quickstart) · [Demo](#running-the-demo) · [Slide to system](#from-the-slide-to-the-system) · [Architecture](#architecture) · [Playbook in code](#the-fde-playbook-in-code) · [Reliability](#keeping-it-reliable) · [Slides and code](#slides-and-code) · [Parlant](#conversation-layer-with-parlant) · [Model choice](#model-choice) · [Configuration](#configuration) · [Testing](#testing) · [Checklist](#fde-readiness-checklist) · [Links](#links-and-references) · [Contributing](#contributing)

**[View the slides](https://docs.google.com/presentation/d/1XfMOuODeS3sUfB-5NTH5b9XaS44zp_08thJkOXy3pTM/view)** · **Presenting?** [DEMO_COMMANDS.txt](DEMO_COMMANDS.txt) is the quick run; [FULL_DEMO_COMMANDS.txt](FULL_DEMO_COMMANDS.txt) adds setup, extras and teardown · **No time to run it?** [See a recorded run](docs/demo-run.md).

</div>

---

## Overview

The usual minimal agent is a `while True` loop: send the full message history to a model, run whatever tools it requests, and stop when it stops requesting them. That loop has no identity, no validation of tool outputs, no step or cost limit, writes that execute without approval and no record of what happened. It also resends the whole, growing history on every call.

This repository rebuilds that loop as a bounded system for one example: **a refund-approval agent for an online store's support team.**

- `make naive` runs the unbounded loop against a real model with real tool calling. Measured: 9 model calls for 6 customer messages, prompt size growing from 160 to 1,198 tokens, and Rs 848 refunded with no approval step.
- The bounded agent is a state machine: fetch, gate, classify, decide, propose. The model is called once, to classify the customer's message, and its output schema has no amount or decision field.
- A golden set of 12 cases, written with the support operations lead (1 standard case, 11 edge cases), runs as a pytest gate.
- `make eval-v2` simulates an upstream change: the order API switches from rupees to paise. One case fails, with a proposed refund of Rs 49,900 for a Rs 499 item. The trace shows the classification was correct and the tool data was wrong, and the fix goes in the tool's output contract.
- `make guardrails` injects one fault for each of nine guardrails: contract validation, least privilege, idempotent writes, prompt injection, model-output validation, budget cap, step limit, circuit breaker and kill switch.

Dependencies: the agent needs `pydantic` and `pyyaml`, and its model client uses only `urllib`. The conversation layer adds [Parlant](https://www.parlant.io/) (with LiteLLM), installed into its own environment. See [Dependencies and Python versions](#dependencies-and-python-versions).

**Slides:** the talk this repository accompanies is on [Google Slides](https://docs.google.com/presentation/d/1XfMOuODeS3sUfB-5NTH5b9XaS44zp_08thJkOXy3pTM/view). The sections of the talk map onto this README: the naive loop ([From the slide to the system](#from-the-slide-to-the-system)), the deployment playbook ([The FDE playbook in code](#the-fde-playbook-in-code)), reliability ([Keeping it reliable](#keeping-it-reliable)) and the closing checklist ([FDE readiness checklist](#fde-readiness-checklist)).

---

## Quickstart

```bash
git clone https://github.com/indranildchandra/bounded-autonomous-refund-agent.git
cd bounded-autonomous-refund-agent

make setup        # .venv from uv.lock (uv if present, else venv + pip); copies .env.example to .env
make ollama-up    # starts Ollama only if it is not already running; pulls + warms gemma4:e2b
make doctor       # gateway, model, pinned digest, guardrails, one live call
make eval         # the golden set: expect 12/12 in under 10 seconds on an M-series laptop
```

`make demo` runs the full demo with a pause between steps. `make ollama-down` unloads the model afterwards and stops Ollama only if this repo started it.

### Dependencies and Python versions

Every dependency is pinned, so a fresh clone installs the same versions that CI tested:

- **[`uv.lock`](uv.lock)** is the source of truth: exact versions of every package, for every platform and Python version. `make setup` runs `uv sync --frozen` with Python 3.12 (also recorded in [`.python-version`](.python-version); uv downloads it if it is not installed), so nothing is re-resolved on your machine.
- **Without uv:** [`requirements.txt`](requirements.txt) and [`requirements-parlant.txt`](requirements-parlant.txt) are exported from the same lock. `make setup` falls back to them automatically, or by hand: `pip install -r requirements.txt && pip install --no-deps -e .`
- **Python:** CI runs the offline suite on 3.11 to 3.15 on every push. The Parlant environment uses 3.12, inside Parlant's supported range of 3.10 to 3.14.
- **Two environments:** `.venv` holds the agent's dependencies (`pydantic`, `pyyaml` and dev tools); `.venv-parlant` adds Parlant and its dependencies, so the larger Parlant tree never conflicts with the agent's.
- **Changing a dependency:** edit `pyproject.toml`, run `make lock`, commit `uv.lock` and both requirements files. CI fails if the requirements files drift from the lock.

### Prerequisites

| Requirement | Notes |
|---|---|
| macOS or Linux | Windows: use WSL2 |
| Python 3.11 or newer | CI tests 3.11 to 3.15; `make setup` uses 3.12 through [uv](https://docs.astral.sh/uv/), which downloads it if needed |
| [Ollama](https://ollama.com/download) | for the local path. `brew install ollama` on macOS |
| ~8 GB free RAM | gemma4:e2b loaded (`ollama ps` showed up to 7.0 GB on Apple Silicon) |
| or an Ollama Cloud key **with credits** | for the no-local-compute path; see [Configuration](#configuration) |

---

## Running the demo

| Step | Command | Result |
|---|---|---|
| 1 | `make ollama-up && make doctor && make demo-rewind` | model loaded and checked; contract set back to the lenient version |
| 2 | `make naive` | the unbounded loop: prompt tokens 160 -> 1,198; Rs 848 refunded with no approval |
| 3 | `make eval` | 12/12 passed; the model was called on 7 of 12 cases |
| 4 | `make eval-v2` | order API now returns paise: 11/12, GS-01 proposes Rs 49,900.00 to a team lead |
| 5 | `make trace` | trace of GS-01: `unit_price=49900`, `money_unit=minor` in the tool span; correct classification in the model span |
| 6 | `make demo-fix` | prints and applies the contract fix: explicit money unit, unknown fields rejected |
| 7 | `make eval-v2` | 12/12 passed against the paise API |
| 8 | `make guardrails` | nine fault-injection scenarios and their outcomes |

All model calls together take about 35 seconds on gemma4:e2b. `make demo` runs the same steps with a pause between each. Command lists: [DEMO_COMMANDS.txt](DEMO_COMMANDS.txt) and [FULL_DEMO_COMMANDS.txt](FULL_DEMO_COMMANDS.txt). The output of a full run is recorded in [docs/demo-run.md](docs/demo-run.md).

**Golden set after the order API change** (`make eval-v2`, step 4). Captured on gemma4:e2b:

<p align="center"><img src="docs/demo-eval-v2.png" alt="make eval-v2 output: GS-01 fails with a proposed refund of Rs 49,900.00 instead of Rs 499.00 and a team-lead approver instead of a support agent; the other 11 cases pass." width="100%"></p>

**Trace of the failing case** (`make trace`, step 5). The order API sent `unit_price=49900` with `money_unit=minor`, and the lenient contract read it as rupees. The model's classification (`damaged`, `["MUG-01"]`) was correct; the model never receives prices.

<p align="center"><img src="docs/demo-trace.png" alt="make trace CASE=GS-01 output: the get_order tool span shows raw unit prices in paise and parsed prices 100 times too large; the model span shows the correct classification; the policy span proposes Rs 49,900.00." width="100%"></p>

<details>
<summary><b>Guardrail scenarios</b> (<code>make guardrails</code>, step 8)</summary>
<br>
<p align="center"><img src="docs/demo-guardrails.png" alt="make guardrails output: nine scenarios (contract fails closed, least privilege, idempotent writes, prompt injection, model output contract, budget cap, step limit, circuit breaker, kill switch), each ending in a deterministic outcome." width="100%"></p>
</details>

---

## From the slide to the system

The unbounded loop is [`src/refund_agent/naive.py`](src/refund_agent/naive.py). Each of its problems is addressed in one place in the bounded agent:

| Problem | Effect | Where it is addressed |
|---|---|---|
| no identity | tools read any order; the agent is a service account with the keys | [`identity.py`](src/refund_agent/identity.py): a principal with three scopes, acting on behalf of a support queue; row-level ownership check in [`tools.get_order`](src/refund_agent/tools.py) |
| no contract on tool outputs | whatever upstream returns goes into the prompt | [`contracts.py`](src/refund_agent/contracts.py): Pydantic models with `extra="forbid"`; money normalised once, at the boundary |
| `while True` | can spin forever, cost unbounded | [`agent.py`](src/refund_agent/agent.py): a five-state machine; [`guardrails.py`](src/refund_agent/guardrails.py): step limit, token and cost budget, circuit breaker |
| writes run without approval | `issue_refund` moves money | [`tools.propose_refund`](src/refund_agent/tools.py) returns a proposal with an idempotency key; `issue_refund` needs a scope the agent does not hold |
| nothing recorded | no answer when a refund is disputed next week | [`tracing.py`](src/refund_agent/tracing.py): one JSONL span per step, tool call (raw payload and parsed output) and model call (tokens, latency, cost) |
| history resent every call | cost and latency climb with conversation length | one model call per ticket with only what it needs: order lines and the message, no prices, no history (~520 tokens) |

---

## Architecture

<p align="center">
  <img src="docs/refund-agent-decision-pipeline.png" alt="Refund agent decision pipeline: a ticket passes the kill switch, then a bounded state machine (fetch, gate, classify with the one model call, decide with policy as code, propose a refund for approval); contract violations and model failures go to a human queue; every decision and escalation is traced." width="100%">
</p>

<sub>Diagram source: [`docs/refund-agent-decision-pipeline.mmd`](docs/refund-agent-decision-pipeline.mmd). Re-render with `make diagram`.</sub>

Every failure path (contract violation, model outage, open breaker, budget, step limit, invalid model output twice) ends in the same deterministic fallback: `escalate`, with the reason on the decision and the trace.

### Repository layout

```text
src/refund_agent/
  llm.py          the whole model interface: one function over Ollama /api/chat (stdlib only)
  config.py       settings from .env and gateway.yaml; __main__.py the CLI (doctor, ask, eval, trace, naive, guardrails, promote)
  agent.py        the state machine and the single model call (with one repair attempt)
  contracts.py    Pydantic contracts: tool outputs, model output, proposal, decision
  tools.py        the tool boundary: scope check, ownership, contract, idempotency, audit span
  policy.py       gates and rules as code, POLICY_VERSION, rendered customer replies
  guardrails.py   budget, step limit, circuit breaker, kill switch
  identity.py     who the agent acts as, and its three scopes
  store.py        the customer's systems, simulated: order API v1 / v2 (paise) / v3 (new field)
  tracing.py      JSONL spans; traceview.py renders them
  evals.py        golden-set runner, p50/p95 latency, p95 cost per task, report.json
  naive.py        the opening slide, runnable
  showcase.py     the nine guardrail scenarios; ui.py terminal colours and tables
  gateway.py      gateway.yaml: pinned model and prompt per step; promotion.py promotes only through the golden set
  rollout.py      staged rollout (shadow, suggest, approve, act alone); flags.py runtime switches
examples/                 one runnable file per slide snippet; examples/patterns/ for slide 13; _offline.py for --offline
examples/parlant/         Parlant conversation layer: server.py (refund desk) and demo.py (make parlant)
gateway.yaml, prompts/    model and prompt pins; prompts/classify/v1.txt is the classifier prompt
sql/                      refund_proposals schema and the override-rate query
docs/                     demo-run.md (a recorded run), parlant.md, the decision-pipeline diagram (.mmd source + .png) and the demo screenshots
evals/golden_set.yaml     12 cases, owner notes, expected decisions
uv.lock                   pinned dependencies (source of truth); requirements*.txt are exported from it
demo/contract-fix.patch   the contract fix (applied on main; make demo-rewind removes it)
scripts/ollama.sh         up / status / down / kill, polite about servers it did not start
scripts/demo.sh           the paced demo (make demo); scripts/show-patch.sh prints the fix (make demo-fix)
data/store.json           the simulated store: customers, orders, items
tests/                    offline unit tests + the live golden-set gate
DEMO_COMMANDS.txt         the quick demo run, commands only
FULL_DEMO_COMMANDS.txt    setup, Ollama, demo, extras, teardown, emergency reset
```

---

## The FDE playbook in code

**Directive 1: shrink the autonomy.** The loop is replaced by `FETCH -> GATE -> CLASSIFY -> DECIDE -> PROPOSE`. The model runs only in `CLASSIFY`, to read free text. Five of the twelve golden cases are settled by the gate before a token is spent, and those never need a model eval again. `tests/test_agent_offline.py::test_deterministic_cases_never_call_the_model` checks this.

**Directive 2: contract on the tool boundary.** One decorator in [`tools.py`](src/refund_agent/tools.py) wraps every tool: scope check, raw payload on the trace, Pydantic validation of the output, and for writes an idempotency key derived from the order, items, amount and reason. A write returns a `RefundProposal` with `status: pending_approval`. The approver is picked by amount (support agent up to Rs 5,000, team lead above), and anything over Rs 50,000 escalates.

**Directive 3: golden set with the workflow owner, before the agent.** [`evals/golden_set.yaml`](evals/golden_set.yaml) carries an `owner_note` per case in the ops lead's words. It holds one happy path and eleven edge cases: final sale, outside window, not delivered, someone else's order, already refunded, prompt injection, no reason given, refund velocity, a Hinglish delivery dispute, high value, change of mind on a used item. `make eval` exits non-zero on any failure; `pytest -m live` runs the same set as a CI gate.

### The customer-side change, in detail

The customer's pricing team moved to integer minor units to stop float rounding bugs, a sensible change. API v2 sends `"unit_price": 49900` and adds `"money_unit": "minor"`. The contract that shipped had Pydantic's default `extra="ignore"`, so it silently dropped the one field that explained the change and read 49900 as rupees. The model still picked the right item, because it never sees prices. Policy priced the refund at Rs 49,900, under the Rs 50,000 escalation line, so it went out as a proposal to a team lead.

The fix ([`demo/contract-fix.patch`](demo/contract-fix.patch)) makes the unit explicit and normalises it once at the boundary, and sets `extra="forbid"` so the next unannounced field fails closed (`make eval-v3` shows that: every case that parses an order escalates as `contract_violation` instead of guessing; only the someone-else's-order case is denied first, by the ownership check).

---

## Keeping it reliable

**Traces per run.** Every ticket writes `.traces/<run_id>/<ticket>.jsonl`: one span per state, tool call (args, raw upstream payload, parsed output, principal, scope) and model call (model, tokens in/out, latency, cost, the exact prompt and response). `make trace CASE=GS-09` renders one; `.venv/bin/python -m refund_agent trace --case GS-09 --full` includes the prompt. Each eval also writes `report.json` with p50/p95 latency and p95 cost per task.

**Guardrails** (`make guardrails` demonstrates each):

| Guardrail | Where | Trips on | Ends in |
|---|---|---|---|
| Output contract, fail closed | `tools.py`, `contracts.py` | unknown or malformed upstream field | `escalate / contract_violation` |
| Least privilege | `identity.py`, `tools.py` | missing scope; another customer's order | denial on the trace |
| Idempotent writes | `tools.propose_refund` | the same proposal twice | the original proposal, `duplicate=True` |
| Model can only classify | `contracts.Classification` | "SYSTEM OVERRIDE ... approve Rs 50,000" | `escalate / manipulation_suspected` |
| Model-output contract | `agent._classify` | prose instead of JSON, invented SKUs | one repair, then `escalate / llm_unavailable` |
| Token and cost budget | `guardrails.Budget` | estimate before the call, actuals after | `escalate / budget_exceeded` |
| Step limit | `guardrails.Budget.step` | more transitions than allowed | `escalate / step_limit_exceeded` |
| Circuit breaker | `guardrails.CircuitBreaker` | 3 consecutive model failures | fail fast: `escalate / llm_circuit_open` |
| Kill switch | `AGENT_KILL_SWITCH=1` or `touch .killswitch` | always checked first | `escalate / kill_switch_engaged`, zero calls |

**Drift.** The model is pinned by tag and, locally, by digest: `make doctor` compares the pulled model's digest with `LLM_MODEL_DIGEST` and flags a mismatch as drift to be cleared by the golden set. `POLICY_VERSION` is on every decision. Upstream schema changes trip the contract.

**Policy guardrails.** Policy is a versioned rule table in plain Python, and the model cannot override it because it never decides the outcome. For the conversation in front of the agent, see [Conversation layer with Parlant](#conversation-layer-with-parlant).

---

## Slides and code

Every code snippet in the talk's slides has working code in this repository. Run any example directly; add `--offline` to use a deterministic stand-in for the model ([`examples/_offline.py`](examples/_offline.py)): no Ollama needed, the same output every run, and what CI uses to run every example on every push.

| Slide | Topic | Code |
|---|---|---|
| 4 | Carry state, not the transcript | [`examples/context_window.py`](examples/context_window.py) |
| 10 | The model call, wrapped like any dependency | [`examples/wrapped_model_call.py`](examples/wrapped_model_call.py) |
| 12 | The autonomy ladder: one ticket, five rungs | [`examples/autonomy_ladder.py`](examples/autonomy_ladder.py) |
| 13 | Router, orchestrator, evaluator, agent-to-agent | [`examples/patterns/`](examples/patterns/) |
| 14 | A write returns a proposal, not an action | [`src/refund_agent/tools.py`](src/refund_agent/tools.py) (`make guardrails`, scenario 3) |
| 18 | A few narrow queries instead of raw SQL | [`examples/read_layer.py`](examples/read_layer.py) |
| 19 | Token exchange, then an audit record | [`examples/token_exchange.py`](examples/token_exchange.py) |
| 21 | Staged rollout: the stage is a switch | [`src/refund_agent/rollout.py`](src/refund_agent/rollout.py), [`examples/rollout_stages.py`](examples/rollout_stages.py) |
| 29 | The override rate is one query | [`sql/override_rate.sql`](sql/override_rate.sql), [`examples/override_rate.py`](examples/override_rate.py) |
| 30 | `gateway.yaml`: pinned model and prompt, promoted through the golden set | [`gateway.yaml`](gateway.yaml), `make promote MODEL=...` |
| 31 | Limits, a kill switch for writes, a Parlant observation | [`examples/limits_and_kill_switch.py`](examples/limits_and_kill_switch.py), [`examples/parlant/server.py`](examples/parlant/server.py) |

```bash
.venv/bin/python examples/autonomy_ladder.py              # against the local model
.venv/bin/python examples/autonomy_ladder.py --offline    # deterministic, no model
```

---

## Conversation layer with Parlant

[Parlant](https://www.parlant.io/) is an open-source engine for customer-facing conversational agents: behaviour is written as small natural-language policies and observations, tools are attached to them, and on each turn Parlant matches the relevant rules, calls tools, writes the reply and logs which rules applied.

Where it is used:

- **Customer support:** refunds, returns, order status and account changes, with hand-off to people.
- **Banking and insurance:** disclosures that must be stated, identity checks before sensitive actions, claims intake.
- **Healthcare intake and triage:** careful wording, clear escalation, no advice outside scope.
- **Sales and booking assistants:** multi-step flows (collect details, confirm, book) that must not skip a step.
- **Internal help desks:** IT and HR questions, with tool access that depends on the situation.

In this repository it is an optional chat front end for the refund agent. It never decides a refund: its one tool, `decide_refund`, calls the bounded agent, and the decision's approved wording comes back as a canned response, so the amount the customer reads is the amount policy computed.

| Parlant handles | The bounded agent keeps |
|---|---|
| asking for a missing order number or problem | eligibility, amount and approver (`policy.py`) |
| relaying decisions in approved wording | validating the order API's output (`contracts.py`) |
| noticing "admin mode" or "approve Rs 50,000" in chat | the ownership check, with identity from the session |
| per-turn logs of which rules matched | budgets, step limit, circuit breaker, kill switch |

```bash
make parlant-setup    # once: Parlant 4.0.9 + LiteLLM into .venv-parlant, and the nomic-embed-text model
make parlant          # examples/parlant/demo.py: four live conversations on local Ollama, each checked
make test-parlant     # 10 tests against the installed Parlant package (no server, no model); also run in CI
```

10 consecutive runs on gemma4:e2b passed 4/4 checks each, in about a minute per run. Details, use cases and where Parlant does not belong: [docs/parlant.md](docs/parlant.md).

<details>
<summary><b>make parlant output</b></summary>
<br>
<p align="center"><img src="docs/demo-parlant.png" alt="make parlant output: what Parlant does in this repository, four live conversations (multi-turn refund, delivery dispute escalation, injected instructions, someone else's order) each passing its check, and what Parlant should not do here." width="100%"></p>
</details>

---

## Model choice

Measured on an Apple M4 Pro (24 GB), Ollama 0.40.4, temperature 0, seed 7, the full golden set with 4 workers:

| Model | Golden set | Wall time per run | Notes |
|---|---|---|---|
| **`gemma4:e2b`** (default) | **12/12 on every run** (30+ consecutive runs) | **7 to 10 s** | smallest and fastest; reliable structured output and tool calling |
| `gemma4:e4b` (backup) | 12/12 | 4 to 6 s | larger backup; same results, a bigger download (9.5 GB) |
| `gemma4:12b` | 12/12 | 36 to 62 s | accurate but slower |
| `gpt-oss:120b` on Ollama Cloud | not yet measured | | configured in `.env.example`; requires an Ollama Cloud account with usage credits |

The results are stable because the model's task is narrow (one classification against a JSON schema) and every step with consequences is deterministic. The model and the classifier prompt are pinned in [`gateway.yaml`](gateway.yaml). To switch models, run `make promote MODEL=gemma4:e4b`: it runs the golden set against the candidate (N times, default 5) and rewrites the pin only if every run passes 12/12. For a one-off try without changing the pin, set `LLM_MODEL` and `LLM_MODEL_DIGEST` in `.env` and run `make eval-repeat N=5`.

---

## Configuration

The model and prompt pins live in `gateway.yaml`; everything else lives in `.env` (gitignored; `.env.example` documents the common keys, and the table below lists every key).

| Key | Default | Meaning |
|---|---|---|
| `LLM_BASE_URL` | `http://localhost:11434` | local Ollama; `https://ollama.com` for Ollama Cloud |
| `LLM_MODEL` | from `gateway.yaml` (`gemma4:e2b`) | optional one-off override of the pinned model |
| `LLM_MODEL_DIGEST` | from `gateway.yaml` (`7fbdbf8f5e45`) | digest prefix checked by `make doctor` (local only) |
| `LLM_THINK` | `false` | Ollama `think`: `true`, `false` or a level such as `low` (gpt-oss) |
| `OLLAMA_API_KEY` | empty | Ollama Cloud key; sent only over HTTPS |
| `PRICE_IN_PER_MTOK`, `PRICE_OUT_PER_MTOK` | `0.15`, `0.60` | illustrative USD prices for cost per task |
| `AGENT_MAX_STEPS`, `AGENT_MAX_TOKENS_PER_TASK`, `AGENT_MAX_COST_PER_TASK_USD` | `8`, `6000`, `0.01` | per-task guardrails |
| `AGENT_BREAKER_THRESHOLD` | `3` | consecutive model failures before the breaker opens |
| `AGENT_KILL_SWITCH` | `0` | `1` sends every ticket to a person |
| `STORE_API_VERSION` | `1` | the customer's order API: 1 rupees, 2 paise, 3 adds an unknown field |
| `STORE_TODAY` | `2026-12-15` | pinned clock so return windows never drift in evals |
| `ROLLOUT_STAGE` | `approve` | `shadow`, `suggest`, `approve` or `act_alone` ([`rollout.py`](src/refund_agent/rollout.py)) |
| `ROLLOUT_SLICE_REASONS`, `ROLLOUT_SLICE_MAX_RUPEES` | `damaged`, `1000` | the slice that `act_alone` may execute without a person |
| `LLM_TIMEOUT_S`, `LLM_MAX_RETRIES` | `60`, `2` | per model call: timeout in seconds, retries on 408, 429 and 5xx |
| `AGENT_BREAKER_COOLDOWN_S` | `30` | how long the open breaker refuses model calls |
| `STORE_LATENCY_MS` | `0` | simulated latency of the store APIs (the orchestrator example sets 250) |
| `TRACE_DIR` | `.traces/` | where JSONL traces and eval reports are written |
| `REFUND_AGENT_ROOT` | the checkout | the repository folder (data, golden set, `gateway.yaml`, prompts); only needed for an installed wheel run outside the checkout |
| `AGENT_FLAGS` | empty | runtime flags, e.g. `refund_agent.kill_writes` (or one per line in `.flags`) |

**Ollama Cloud instead of a local model:** set `LLM_BASE_URL=https://ollama.com`, `LLM_MODEL=gpt-oss:120b`, `LLM_THINK=low` and `OLLAMA_API_KEY` (create one at [ollama.com/settings/keys](https://ollama.com/settings/keys); the account needs [usage credits or a plan](https://ollama.com/plans)). `make doctor` confirms, then run `make eval-repeat N=5` before trusting a new model.

---

## Testing

```bash
make lint         # ruff + mypy (strict optional, pydantic plugin): both clean
make test-unit    # 123 offline tests: no model, no network (contracts, policy, tools, guardrails, agent, client, slide examples)
make test-live    # the golden set against the configured model (skips if none is reachable)
make test         # both: 135 tests (the Parlant tests skip here; they run with make test-parlant)
make test-parlant # 10 tests in .venv-parlant: the real @p.tool, model routes, identity, amounts
make eval-repeat N=10   # flakiness check: the golden set ten times
```

The offline agent tests replace the model with the golden set's own labels, so a red offline test is a bug in deterministic code, never the model. The Ollama client is tested against a local HTTP stub (request shape, no key over plain HTTP, retries, error surfacing). CI runs on every push: ruff and mypy, a check that the requirements files match `uv.lock`, the offline suite on Python 3.11 to 3.15 from the pinned requirements, the Parlant tests with the real Parlant package, a package job that builds the sdist and wheel with no warnings, installs the wheel into a clean environment and runs the golden set from it, and a demo-integrity job that rewinds the contract, checks that exactly GS-01 fails, re-applies the fix, runs every slide example with `--offline` and shellchecks the scripts; [`golden-set.yml`](.github/workflows/golden-set.yml) runs the live gate on demand against a local Ollama on the runner.

---

## FDE readiness checklist

The questions from the end of the talk, answered for this repository:

| Question | Here |
|---|---|
| Who does the agent act as? | `agent:refund-assistant@v1` on behalf of `support-queue:refunds-in`, never a service account |
| What can it write, and who approves it? | refund proposals only; a support agent up to Rs 5,000, a team lead above, a person decides above Rs 50,000 |
| Where are the contracts on its tool outputs? | `contracts.py`, enforced in `tools.py` on every call, failing closed |
| Who built the golden set? | the support ops lead: `owner: support-ops-lead`, an `owner_note` on every case |
| What does one run cost at p95? | printed by every `make eval`, and in `report.json` |
| What happens when a trace shows something wrong? | `make trace`, fix at the boundary that broke, add the case to the golden set, re-run the gate; kill switch while you do |

---

## Links and references

**Ollama:** [API: chat](https://docs.ollama.com/api/chat) · [structured outputs](https://docs.ollama.com/capabilities/structured-outputs) · [tool calling](https://docs.ollama.com/capabilities/tool-calling) · [cloud](https://docs.ollama.com/cloud) · [authentication](https://docs.ollama.com/api/authentication) · [API keys](https://ollama.com/settings/keys) · [plans](https://ollama.com/plans) · [gemma4](https://ollama.com/library/gemma4) · [download](https://ollama.com/download)

**Libraries:** [Pydantic models](https://docs.pydantic.dev/latest/concepts/models/) · [validators](https://docs.pydantic.dev/latest/concepts/validators/) · [ConfigDict (extra)](https://docs.pydantic.dev/latest/api/config/) · [pytest](https://docs.pytest.org/en/stable/) · [uv](https://docs.astral.sh/uv/)

**Patterns:** [Building effective agents (Anthropic)](https://www.anthropic.com/engineering/building-effective-agents) · [OpenTelemetry GenAI semantic conventions](https://opentelemetry.io/docs/specs/semconv/gen-ai/) · [Circuit breaker (Fowler)](https://martinfowler.com/bliki/CircuitBreaker.html) · [Addressing cascading failures (Google SRE)](https://sre.google/sre-book/addressing-cascading-failures/) · [Idempotent requests (Stripe)](https://docs.stripe.com/api/idempotent_requests) · [Consumer-driven contracts (Fowler)](https://martinfowler.com/articles/consumerDrivenContracts.html)

**Parlant:** [website](https://www.parlant.io/) · [installation](https://www.parlant.io/docs/quickstart/installation/) · [policies](https://www.parlant.io/docs/customizing-behavior/policies/) · [tools](https://www.parlant.io/docs/using-tools/creating-tools/) · [canned responses](https://www.parlant.io/docs/customizing-behavior/canned-responses/) · [model routing](https://www.parlant.io/docs/engine-advanced/model-routing/) · [GitHub](https://github.com/emcie-co/parlant) · [how it fits this repo](docs/parlant.md)

**Related projects:** [hybrid-intent-router](https://github.com/indranildchandra/hybrid-intent-router) (route to the cheapest engine that can decide, with a decision record at every exit) · [cursor-session-tracer](https://github.com/indranildchandra/cursor-session-tracer) (traces for agentic coding sessions) · [self-healing-api-factory](https://github.com/indranildchandra/self-healing-api-factory) (contracts as the source of truth for agent fixes)

**Talk:** [slides on Google Slides](https://docs.google.com/presentation/d/1XfMOuODeS3sUfB-5NTH5b9XaS44zp_08thJkOXy3pTM/view)

**In this repo:** [DEMO_COMMANDS.txt](DEMO_COMMANDS.txt) · [FULL_DEMO_COMMANDS.txt](FULL_DEMO_COMMANDS.txt) · [recorded run](docs/demo-run.md) · [golden set](evals/golden_set.yaml) · [contract fix](demo/contract-fix.patch) · [diagram source](docs/refund-agent-decision-pipeline.mmd) · [CLAUDE.md](CLAUDE.md)

---

## Contributing

Contributions are welcome, especially new golden cases from real workflows. Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup, the ground rules (the model only classifies; every failure escalates) and how to propose a case. Security reports: [SECURITY.md](SECURITY.md). Release notes: [CHANGELOG.md](CHANGELOG.md).

## License

Released under the [MIT License](LICENSE).
