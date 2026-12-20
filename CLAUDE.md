# CLAUDE.md

Context for coding agents working in `bounded-autonomous-refund-agent`.

## What this repo is

The runnable companion to the "Bounded Autonomy" session: a refund-approval agent for an online store, built as an explicit state machine (FETCH -> GATE -> CLASSIFY -> DECIDE -> PROPOSE) with one model call, contracts on every tool output, policy as code, a golden set, traces and guardrails. Model calls go to Ollama (local `gemma4:e2b` by default, or Ollama Cloud) through `src/refund_agent/llm.py`, stdlib only.

## Invariants (do not break)

- The decision path (`src/refund_agent`) uses no LLM SDK: `llm.chat` is its only model interface; keep it stdlib. Parlant is used only in the conversation layer (`examples/parlant`).
- The model only classifies. `contracts.Classification` must never gain an amount or outcome field. Amounts and outcomes come from `policy.py`.
- Every tool goes through the `tools.tool` decorator: scope check, raw payload and parsed output on the span, contract validation, fail closed. Writes return proposals; the agent's principal never holds `refunds:execute`.
- Every failure path ends in `escalate` with a reason code. Never guess.
- `main` ships the FIXED contract. `demo/contract-fix.patch` must apply in reverse cleanly (`git apply -R --check demo/contract-fix.patch`); CI checks it. If you change `contracts.py`, regenerate the patch so that rewinding still removes only the money-unit fix.
- The demo story depends on numbers: GS-01 must fail under API v2 with the lenient contract (Rs 49,900, under the Rs 50,000 escalation line) and only GS-01. `tests/test_agent_offline.py` and a rewound `make eval-v2` check this.
- Changing a policy rule means bumping `POLICY_VERSION` and re-running the golden set.
- The store clock is pinned (`STORE_TODAY`); do not use `date.today()` in policy.
- The classifier prompt lives in `prompts/classify/vN.txt`, pinned with the model in `gateway.yaml`. A prompt change is a new version file, promoted with `make promote PROMPT=prompts/classify@vN`; never edit a released version in place.
- `rollout.py` defaults to the `approve` stage; the demo depends on that default. Only the rollout service executes refunds, under its own identity, and only inside the slice.
- Every slide snippet has code in `examples/` or `src/` (the README's "Slides and code" table). `tests/test_slides.py` and the CI `demo-integrity` job run every example with `--offline`; keep them passing, and keep the lines a slide quotes stable.

## Parlant (optional)

`examples/parlant/` is a conversation layer in front of the agent. It must never decide a refund: its only tool calls `agent.handle` and relays `reply_to_customer` as a canned response. It runs in `.venv-parlant` (`make parlant-setup`); nothing under `src/` may import `parlant`. `server.py` must not use `from __future__ import annotations` (Parlant's `@p.tool` inspects the real `ToolContext` annotation).

## Commands

```bash
make lint            # ruff + mypy, must be clean
make test-unit       # must pass before any commit (offline)
make test            # plus the live golden set if a model is reachable
make test-parlant    # if you touched examples/parlant
make lock            # after changing dependencies: uv.lock + both requirements files
make demo-state      # FIXED on main
DEMO_NO_PAUSE=1 make demo    # full rehearsal; leaves the contract FIXED
```

## Style

No emojis and no em-dashes in docs or code comments. Money in rupees as `Decimal` inside the agent. Match the surrounding comment density.
