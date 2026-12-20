# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.0.0] - 2026-12-21

The first stable release: the version the talk refers to.

### Added

- Optional Parlant conversation layer (`examples/parlant`): a refund desk whose one tool calls the bounded agent, and a demo (`examples/parlant/demo.py`, `make parlant`) with four checked live conversations on local Ollama. Parlant is installed as the `parlant` extra into its own environment.
- `docs/parlant.md`: what Parlant is for, its use cases, and where it does and does not fit this repository.
- A customer reply for orders that belong to another account.
- Parlant tests (`tests/test_parlant.py`, `make test-parlant`) against the installed Parlant package, run in a dedicated CI job on every push.
- `requirements.txt` and `requirements-parlant.txt`, exported from `uv.lock` for installs without uv; `.python-version` (3.12). CI installs from them and fails if they drift from the lock.
- Code for every slide snippet, listed in the README's "Slides and code" table: `examples/context_window.py`, `wrapped_model_call.py`, `autonomy_ladder.py`, `examples/patterns/` (router, orchestrator, evaluator, delegation), `read_layer.py`, `token_exchange.py`, `rollout_stages.py`, `override_rate.py` with `sql/`, `limits_and_kill_switch.py`. Each runs with the local model, or with `--offline` (a deterministic stand-in, `examples/_offline.py`), which CI uses on every push; `tests/test_slides.py` covers them and the new modules below.
- `gateway.yaml` and `prompts/classify/v1.txt`: the classifier's model and prompt are pinned in config; every run records the prompt version. `make promote` rewrites a pin only when the golden set passes.
- `src/refund_agent/rollout.py` (shadow, suggest, approve, act alone; default approve, unchanged behaviour) and `flags.py` (`refund_agent.kill_writes`).
- `guardrails.guarded` and `agent.run_refund_agent`: limits, timeout and a human-queue fallback around one ticket.
- Parlant refund desk: an observation (condition and note) for refunds above the order total, and an explicit instruction to call the decision tool when the message already has the order and the problem.

- `docs/demo-run.md`: the output of a full demo run, recorded, for readers who do not want to run it.

### Changed

- CI tests Python 3.11 to 3.15, on actions/checkout, setup-python and upload-artifact v7 (Node 24).
- The live golden-set workflow uploads its traces: they were written to temporary folders outside `.traces/`, and the upload skipped hidden folders.
- A CI `package` job builds the sdist and wheel (no warnings allowed), installs the wheel into a clean environment and runs the golden set from it. An installed wheel now finds the repository from the working directory or `REFUND_AGENT_ROOT`, and says so clearly when it cannot.
- `scripts/ollama.sh` and the live golden-set workflow take the model from `gateway.yaml`; the workflow installs the pinned requirements. `ollama.sh` no longer exits silently when `.env` or `gateway.yaml` is missing, and says so when no digest is pinned.
- `.gitignore` covers editor and coding-assistant settings (`.vscode/`, `.cursor/`, `.claude/`, `CLAUDE.local.md`).
- Packaging metadata uses an SPDX license expression (no build warnings).

## [0.1.0] - 2026-12-20

### Added

- Refund agent as an explicit state machine (fetch, gate, classify, decide, propose) with a single model call whose schema has no amount or decision field.
- Pydantic contracts on every tool output, scope and ownership checks, idempotent refund proposals in place of direct writes.
- Policy as versioned code with gates that settle 5 of 12 golden cases before any model call.
- Golden set of 12 cases with owner notes, an eval runner (p50/p95 latency, p95 cost per task) and a pytest gate.
- JSONL traces per run and a terminal trace viewer.
- Guardrails: token and cost budget, step limit, circuit breaker, kill switch, model-output contract with one repair attempt.
- The opening-slide naive agent, runnable, and the paise contract-change demo with its fix as a patch.
- Standard-library Ollama client for a local model (default `gemma4:e2b`) or Ollama Cloud.
- Ollama lifecycle script that never stops a server it did not start.
- CI: lint (ruff, mypy), offline tests on Python 3.11 to 3.13, demo integrity; on-demand live golden-set workflow.

[Unreleased]: https://github.com/indranildchandra/bounded-autonomous-refund-agent/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/indranildchandra/bounded-autonomous-refund-agent/compare/v0.1.0...v1.0.0
[0.1.0]: https://github.com/indranildchandra/bounded-autonomous-refund-agent/releases/tag/v0.1.0
