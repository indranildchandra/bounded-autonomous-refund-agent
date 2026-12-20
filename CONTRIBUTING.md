# Contributing

Thanks for your interest. This repository is the companion to a talk, so changes are judged by one question: does the code still show, plainly, how to bound an agent inside a customer's stack?

## Development setup

```bash
make setup          # .venv with the package and dev tools (uv if available, else venv + pip)
make ollama-up      # only for live runs: starts Ollama if needed, pulls and warms gemma4:e2b
make doctor
```

## Before you open a pull request

```bash
make lint           # ruff + mypy, both must be clean
make test-unit      # offline tests: no model, no network
make test-live      # the golden set against a real model (needs make ollama-up)
make demo-state     # must print: contract: FIXED
```

CI runs lint, the offline suite on Python 3.11 to 3.13, and a demo-integrity job that rewinds the contract and checks that exactly one golden case fails.

## Ground rules

- **The model only classifies.** Do not add an amount, outcome or decision field to `contracts.Classification`. Amounts and outcomes come from `policy.py`.
- **Every tool goes through the `tools.tool` decorator.** Writes return proposals; the agent's principal never gets `refunds:execute`.
- **Every failure path escalates to a person** with a reason code. Never guess.
- **Policy changes bump `POLICY_VERSION`** and come with golden-set evidence.
- **No agent framework and no LLM SDK.** `llm.chat` stays standard library only.
- **The demo patch must keep applying.** If you change `src/refund_agent/contracts.py`, regenerate `demo/contract-fix.patch` so `git apply -R --check demo/contract-fix.patch` still passes.
- Style: no emojis, no em-dashes in docs or comments. Money is `Decimal` rupees inside the agent.

## Proposing a golden-set case

Golden cases come from the people who own the workflow. Open a **Golden case** issue with the ticket text, the order facts, the decision you expect and why (in the owner's words). Each accepted case lands in `evals/golden_set.yaml` with an `owner_note`, and a `label` if the model is involved, so the offline tests can isolate the deterministic code.

## Changing the model

Change `LLM_MODEL` and `LLM_MODEL_DIGEST` in `.env`, then run `make eval-repeat N=5`. A model change is a deploy: it ships only when the golden set is green on every repeat.
