## What and why

<!-- One or two sentences. Link the issue if there is one. -->

## Checklist

- [ ] `make lint` is clean (ruff, mypy)
- [ ] `make test-unit` passes
- [ ] `make test-live` passes, if the change touches the model step, prompts or policy
- [ ] `POLICY_VERSION` bumped, if a rule changed
- [ ] `make demo-state` prints FIXED and `git apply -R --check demo/contract-fix.patch` passes
- [ ] README and command files updated, if behaviour or commands changed
