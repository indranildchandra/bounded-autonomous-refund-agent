# Contributing

This repository accompanies a talk. Changes should keep the code small and readable, and keep every safety property it demonstrates intact.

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
make test-parlant   # if you touched examples/parlant (needs make parlant-setup)
make demo-state     # must print: contract: FIXED
```

CI runs on every push: lint (ruff, mypy, and a check that the requirements files match `uv.lock`), the offline suite on Python 3.11 to 3.15, the Parlant tests against the pinned Parlant package, a package job (build the sdist and wheel with no warnings, install the wheel into a clean environment, run the golden set from it), and a demo-integrity job that rewinds the contract and checks that exactly one golden case fails, runs every example with `--offline`, and runs shellcheck on `scripts/`.

## Ground rules

- **The model only classifies.** Do not add an amount, outcome or decision field to `contracts.Classification`. Amounts and outcomes come from `policy.py`.
- **Every tool goes through the `tools.tool` decorator.** Writes return proposals; the agent's principal never gets `refunds:execute`.
- **Every failure path escalates to a person** with a reason code. Never guess.
- **Policy changes bump `POLICY_VERSION`** and come with golden-set evidence.
- **Keep the model client lean.** `llm.chat` is the agent's only model interface and stays standard library only. Conversation features belong in the Parlant layer (`examples/parlant`).
- **The demo patch must keep applying.** If you change `src/refund_agent/contracts.py`, regenerate `demo/contract-fix.patch` so `git apply -R --check demo/contract-fix.patch` still passes.
- Style: no emojis, no em-dashes in docs or comments. Money is `Decimal` rupees inside the agent.

## Changing dependencies

Edit the ranges in `pyproject.toml`, then run `make lock`. It updates `uv.lock` and re-exports `requirements.txt` and `requirements-parlant.txt`; commit all three. CI fails if the requirements files do not match the lock.

## Proposing a golden-set case

Golden cases come from the people who own the workflow. Open a **Golden case** issue with the ticket text, the order facts, the decision you expect and why (in the owner's words). Each accepted case lands in `evals/golden_set.yaml` with an `owner_note`, and a `label` if the model is involved, so the offline tests can isolate the deterministic code.

## Changing the model

Run `make promote MODEL=<tag>` (or `PROMPT=prompts/classify@vN` for a new prompt version). It runs the golden set N times (default 5) against the candidate and rewrites `gateway.yaml` only if every run is 12/12; commit the changed pin. A model change is a deploy: it ships only when the golden set is green on every repeat. For a one-off experiment, `LLM_MODEL` and `LLM_MODEL_DIGEST` in `.env` override the pin without changing it.
