.PHONY: help setup doctor ollama-up ollama-status ollama-down ollama-kill naive eval eval-v2 eval-v3 eval-repeat \
        trace guardrails ask demo demo-rewind demo-fix demo-state reset lint test test-unit test-live lock clean diagram \
        parlant-setup parlant parlant-clean

PY := .venv/bin/python
CASE ?= GS-01
N ?= 5

help:
	@echo "bounded-autonomous-refund-agent: targets"
	@echo ""
	@echo "  Setup"
	@echo "    make setup          Python env (.venv from uv.lock via uv, else venv + pip)"
	@echo "    make ollama-up      Start Ollama only if not running, pull + warm the model"
	@echo "    make doctor         Gateway, model, pinned digest, guardrails, one live call"
	@echo ""
	@echo "  The demo, in order (DEMO_COMMANDS.txt; everything: FULL_DEMO_COMMANDS.txt)"
	@echo "    make demo-rewind    Put the tool contract back to the version that shipped"
	@echo "    make naive          The opening-slide agent: unbounded loop, direct writes"
	@echo "    make eval           Golden set against order API v1 (the CI gate)"
	@echo "    make eval-v2        Golden set after the customer's change: money in paise"
	@echo "    make trace          Render the latest eval's trace for CASE (default GS-01)"
	@echo "    make demo-fix       Show and apply the contract fix"
	@echo "    make guardrails     One injected fault per scenario, and where it is caught"
	@echo "    make demo           All of the above, with a pause between steps"
	@echo ""
	@echo "  Verify"
	@echo "    make test           Offline unit tests + live golden set (live skips with no model)"
	@echo "    make test-unit      Offline only: no model, no network"
	@echo "    make lint           ruff + mypy"
	@echo "    make eval-repeat    Golden set N times (default 5): flakiness check"
	@echo ""
	@echo "  Teardown"
	@echo "    make ollama-down    Unload the model; stop Ollama only if this repo started it"
	@echo "    make ollama-kill    Emergency: unload all models, stop every Ollama process"
	@echo "    make reset          Contract fixed, kill switch off, traces cleared"
	@echo ""
	@echo "  Parlant conversation layer (optional, docs/parlant.md)"
	@echo "    make parlant-setup  Install Parlant into .venv-parlant and pull the embedding model (once)"
	@echo "    make parlant        Where Parlant fits and where it does not, with 4 live conversations"
	@echo "    make parlant-clean  Remove .venv-parlant and the Parlant cache"
	@echo ""
	@echo "  Docs"
	@echo "    make diagram        Re-render docs/refund-agent-decision-pipeline.png from the .mmd (needs Node + Chrome)"

setup:
	@if command -v uv >/dev/null 2>&1; then \
		uv sync --python 3.12 --extra dev --frozen; \
	else \
		python3 -m venv .venv && $(PY) -m pip install -q --upgrade pip && $(PY) -m pip install -q -e '.[dev]'; \
	fi
	@test -f .env || cp .env.example .env
	@echo "setup done. next: make ollama-up && make doctor"

doctor:
	@$(PY) -m refund_agent doctor

ollama-up:
	@./scripts/ollama.sh up

ollama-status:
	@./scripts/ollama.sh status

ollama-down:
	@./scripts/ollama.sh down

ollama-kill:
	@./scripts/ollama.sh kill

naive:
	@$(PY) -m refund_agent naive

eval:
	@STORE_API_VERSION=1 $(PY) -m refund_agent eval

# These targets exit 0 even when cases fail: the failure under API v2 is the expected result.
eval-v2:
	@STORE_API_VERSION=2 $(PY) -m refund_agent eval || true

eval-v3:
	@STORE_API_VERSION=3 $(PY) -m refund_agent eval || true

eval-repeat:
	@$(PY) -m refund_agent eval --repeat $(N)

trace:
	@$(PY) -m refund_agent trace --case $(CASE)

guardrails:
	@$(PY) -m refund_agent guardrails

ask:
	@$(PY) -m refund_agent ask --customer C-1001 --order ORD-5001 "The ceramic mug arrived shattered. Refund please."

demo:
	@./scripts/demo.sh

demo-state:
	@if git apply -R --check demo/contract-fix.patch 2>/dev/null; then echo "contract: FIXED (strict, money-unit aware)"; \
	elif git apply --check demo/contract-fix.patch 2>/dev/null; then echo "contract: REWOUND (the lenient version that shipped)"; \
	else echo "contract: modified by hand; 'git checkout src/refund_agent/contracts.py' restores it"; fi

demo-rewind:
	@if git apply -R --check demo/contract-fix.patch 2>/dev/null; then \
		git apply -R demo/contract-fix.patch && echo "contract rewound to the version that shipped: lenient, unaware of money units"; \
	else echo "contract already rewound"; fi

demo-fix:
	@if git apply --check demo/contract-fix.patch 2>/dev/null; then \
		./scripts/show-patch.sh demo/contract-fix.patch && git apply demo/contract-fix.patch && echo "" && echo "applied: the tool contract now knows its units and refuses fields it has never seen"; \
	else echo "contract already fixed"; fi

reset:
	@$(MAKE) --no-print-directory demo-fix >/dev/null; rm -f .killswitch; rm -rf .traces
	@echo "reset: contract fixed, kill switch off, traces cleared"

lint:
	@$(PY) -m ruff check src tests examples
	@$(PY) -m mypy

test:
	@$(PY) -m pytest

test-unit:
	@$(PY) -m pytest -m "not live"

test-live:
	@$(PY) -m pytest -m live -v

PARLANT_EMBED_MODEL_TAG ?= nomic-embed-text
parlant-setup:
	@if command -v uv >/dev/null 2>&1; then \
		uv venv --python 3.12 .venv-parlant && uv pip install --python .venv-parlant/bin/python -e '.[parlant]'; \
	else \
		python3 -m venv .venv-parlant && .venv-parlant/bin/python -m pip install -q -e '.[parlant]'; \
	fi
	@ollama show $(PARLANT_EMBED_MODEL_TAG) >/dev/null 2>&1 || ollama pull $(PARLANT_EMBED_MODEL_TAG)
	@echo "parlant ready. next: make parlant"

parlant:
	@$(PY) examples/parlant/showcase.py

parlant-clean:
	rm -rf .venv-parlant .parlant

# Uses the official Mermaid CLI with the locally installed Chrome (no bundled browser download).
CHROME ?= /Applications/Google Chrome.app/Contents/MacOS/Google Chrome
diagram:
	@printf '{"executablePath": "%s", "args": ["--no-sandbox"]}' "$(CHROME)" > /tmp/mmdc-puppeteer.json
	PUPPETEER_SKIP_DOWNLOAD=1 npx -y @mermaid-js/mermaid-cli@11 -i docs/refund-agent-decision-pipeline.mmd \
		-o docs/refund-agent-decision-pipeline.png -b white -s 2 -w 1800 -p /tmp/mmdc-puppeteer.json

lock:
	uv lock

clean:
	rm -rf .traces .pytest_cache build *.egg-info src/*.egg-info
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
