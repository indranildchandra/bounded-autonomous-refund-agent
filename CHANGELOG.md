# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Optional Parlant conversation layer (`examples/parlant`): a refund desk whose one tool calls the bounded agent, and a showcase (`make parlant`) with four checked live conversations on local Ollama. Parlant is an optional extra installed into its own environment; the core agent does not import it.
- `docs/parlant.md`: what Parlant is for, its use cases, and where it does and does not fit this repository.
- A customer reply for orders that belong to another account.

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

[Unreleased]: https://github.com/indranildchandra/bounded-autonomous-refund-agent/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/indranildchandra/bounded-autonomous-refund-agent/releases/tag/v0.1.0
