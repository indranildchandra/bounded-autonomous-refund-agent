# Security policy

## Reporting a vulnerability

Please do not post exploit details in a public issue. Instead, [open an issue](https://github.com/indranildchandra/bounded-autonomous-refund-agent/issues/new?template=bug_report.yml) titled **"Security contact request"** with no details, and the maintainer will follow up to arrange a private channel. You should get a response within a few days.

## Scope

This is a demonstration repository: the store, customers and refunds are simulated, and no real money moves. Reports are still welcome where the code teaches an unsafe pattern, for example:

- a way for ticket text to change an outcome or amount (prompt injection reaching policy),
- a tool call that bypasses the scope, ownership or contract checks in `tools.py`,
- a path where a failure does not end in escalation to a person,
- a secret that could be logged, traced or sent over plain HTTP.

## Secrets

The only secret is `OLLAMA_API_KEY`, read from a gitignored `.env`. The client sends it only to HTTPS endpoints (`tests/test_llm.py::test_key_is_never_sent_to_plain_http`), and traces never record headers.
