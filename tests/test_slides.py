"""The code behind each slide snippet: production pieces in src/ and the runnable examples.

Everything here is offline: the examples run with --offline, which swaps in a deterministic model.
"""

import importlib.util
import json
import os
import sqlite3
import sys
import time
from decimal import Decimal
from pathlib import Path

import pytest

from fakes import DownModel, LabelModel
from refund_agent import agent, evals, flags, gateway, promotion, rollout, store
from refund_agent.contracts import RefundProposal, Ticket
from refund_agent.guardrails import Budget, BudgetExceeded, guarded
from refund_agent.tracing import Tracer

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
sys.path.insert(0, str(EXAMPLES))


def load(relative: str):
    path = EXAMPLES / relative
    name = "example_" + relative.replace("/", "_").removesuffix(".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module   # dataclasses and pydantic resolve annotations through sys.modules
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """A developer's .env or .flags must not change what these tests see."""
    for key in ("AGENT_FLAGS", "ROLLOUT_STAGE", "ROLLOUT_SLICE_REASONS", "ROLLOUT_SLICE_MAX_RUPEES",
                "LLM_MODEL", "LLM_MODEL_DIGEST", "PROMPT_REF_OVERRIDE", "STORE_API_VERSION"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("AGENT_KILL_SWITCH", "0")
    monkeypatch.setattr(flags, "FLAGS_FILE", tmp_path / ".flags")
    monkeypatch.setattr(agent, "_SHARED", {})


def case(case_id):
    return next(c for c in evals.load_cases() if c["id"] == case_id)


@pytest.fixture
def offline_chat(monkeypatch):
    from _offline import OfflineModel

    model = OfflineModel()
    monkeypatch.setattr(agent.llm_module, "chat", model)
    return model


# --- slide 30: gateway.yaml --------------------------------------------------------------------


def test_gateway_pins_the_model_and_prompt():
    step = gateway.step("refund-classifier")
    assert step.model_ref == "ollama/gemma4:e2b@7fbdbf8f5e45"
    assert step.prompt_ref == "prompts/classify@v1"
    assert step.gate_passes(1.0) and not step.gate_passes(11 / 12)


def test_settings_read_the_gateway_and_env_overrides(monkeypatch):
    from refund_agent.config import settings

    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_MODEL_DIGEST", raising=False)
    assert (settings().model, settings().model_digest) == ("gemma4:e2b", "7fbdbf8f5e45")
    monkeypatch.setenv("LLM_MODEL", "other:tag")
    assert settings().model == "other:tag"


def test_classifier_prompt_comes_from_the_versioned_file():
    text = (ROOT / "prompts" / "classify" / "v1.txt").read_text()
    assert agent.classifier_prompt() == text.rstrip("\n") == agent.CLASSIFIER_PROMPT


def test_runs_record_the_prompt_version(offline_chat):
    _, tracer = agent.handle(evals.ticket_for(case("GS-01")))
    root = next(s for s in tracer.spans if s.kind == "run")
    assert root.attrs["prompt"] == "prompts/classify@v1" and len(root.attrs["prompt_sha"]) == 12


def test_prompt_override_is_only_a_valid_ref(monkeypatch):
    monkeypatch.setenv("PROMPT_REF_OVERRIDE", "prompts/classify@v1")
    assert gateway.active_prompt()[0] == "prompts/classify@v1"
    monkeypatch.setenv("PROMPT_REF_OVERRIDE", "prompts/classify@v99")
    with pytest.raises(gateway.GatewayError):
        gateway.active_prompt()


@pytest.fixture
def temp_gateway(tmp_path, monkeypatch):
    path = tmp_path / "gateway.yaml"
    path.write_text((ROOT / "gateway.yaml").read_text())
    monkeypatch.setattr(gateway, "GATEWAY_FILE", path)
    return path


def test_pin_rewrites_one_line_and_keeps_comments(temp_gateway):
    gateway.pin("refund-classifier", model_ref="ollama/gemma4:e4b@eb2177adf764")
    text = temp_gateway.read_text()
    assert "ollama/gemma4:e4b@eb2177adf764" in text and "never \"latest\"" in text
    assert gateway.step().model == "gemma4:e4b"


def test_promote_only_when_the_golden_set_passes(temp_gateway, monkeypatch):
    monkeypatch.setattr(promotion, "local_digest", lambda model: "eb2177adf764")
    good = promotion.promote(model="gemma4:e4b", repeat=2,
                             runtime=lambda: agent.Runtime(chat=LabelModel(evals.load_cases())))
    assert good.promoted and good.pass_rates == [1.0, 1.0]
    assert "gemma4:e4b@eb2177adf764" in temp_gateway.read_text()


def test_promote_refuses_a_failing_candidate(temp_gateway, monkeypatch):
    before = temp_gateway.read_text()
    monkeypatch.setattr(promotion, "local_digest", lambda model: "deadbeef0000")
    bad = promotion.promote(model="broken:model", repeat=1, runtime=lambda: agent.Runtime(chat=DownModel()))
    assert not bad.promoted and bad.pass_rates[0] < 1.0
    assert temp_gateway.read_text() == before


# --- slide 21: staged rollout, slide 31: flags ---------------------------------------------------


def proposal(amount: str, reason: str = "damaged") -> RefundProposal:
    return RefundProposal(proposal_id="RP-TEST", idempotency_key="k", order_id="ORD-5001", skus=["MUG-01"],
                          amount=Decimal(amount), reason=reason, approver="support_agent", proposed_by="a",
                          on_behalf_of="b", status="pending_approval", created_at="2026-12-15T00:00:00")


@pytest.mark.parametrize(("stage", "amount", "action"), [
    (rollout.Stage.SHADOW, "499", "logged"),
    (rollout.Stage.SUGGEST, "499", "shown_to_rep"),
    (rollout.Stage.APPROVE, "499", "queued_for_approval"),
    (rollout.Stage.ACT_ALONE, "499", "executed"),
    (rollout.Stage.ACT_ALONE, "5499", "queued_for_approval"),
])
def test_the_stage_is_a_switch(stage, amount, action):
    ledger = store.RefundLedger()
    assert rollout.route(proposal(amount), stage, ledger).action == action
    assert len(ledger.executed) == (1 if action == "executed" else 0)


def test_slice_is_by_reason_too():
    assert not rollout.in_slice(proposal("100", reason="changed_mind"))


def test_kill_writes_flag_stops_execution(monkeypatch):
    monkeypatch.setenv("AGENT_FLAGS", "refund_agent.kill_writes")
    ledger = store.RefundLedger()
    routed = rollout.route(proposal("499"), rollout.Stage.ACT_ALONE, ledger)
    assert routed.action == "human_queue" and not ledger.executed


def test_flags_file(tmp_path, monkeypatch):
    monkeypatch.setattr(flags, "FLAGS_FILE", tmp_path / ".flags")
    assert not flags.on(flags.KILL_WRITES)
    (tmp_path / ".flags").write_text("refund_agent.kill_writes\n")
    assert flags.on(flags.KILL_WRITES)


def test_default_stage_is_approve_and_non_writes_are_not_routed(monkeypatch):
    monkeypatch.delenv("ROLLOUT_STAGE", raising=False)
    assert rollout.current_stage() is rollout.Stage.APPROVE
    rt = agent.Runtime(chat=LabelModel(evals.load_cases()))
    denied, _ = agent.handle(evals.ticket_for(case("GS-02")), rt)
    assert rollout.route_decision(denied, rt.ledger).action == "no_write"
    proposed, _ = agent.handle(evals.ticket_for(case("GS-01")), rt)
    assert rollout.route_decision(proposed, rt.ledger).action == "queued_for_approval"


# --- slide 31: guarded ---------------------------------------------------------------------------


def test_guarded_falls_back_on_timeout_trip_and_error(monkeypatch):
    calls = []

    def fallback(req, reason):
        calls.append(reason)
        return reason

    @guarded(max_steps=8, max_cost_usd=0.01, timeout_s=0.2, fallback=fallback)
    def slow(req, budget):
        time.sleep(1)

    @guarded(max_steps=8, max_cost_usd=0.01, timeout_s=5, fallback=fallback)
    def trips(req, budget):
        raise BudgetExceeded("over")

    @guarded(max_steps=8, max_cost_usd=0.01, timeout_s=5, fallback=fallback)
    def breaks(req, budget):
        raise KeyError("bug")

    @guarded(max_steps=3, max_cost_usd=0.01, timeout_s=5, fallback=fallback)
    def fine(req, budget):
        assert isinstance(budget, Budget) and budget.max_steps == 3
        return "ok"

    assert [slow(1), trips(1), breaks(1), fine(1)] == ["timeout", "budget_exceeded", "unexpected_error", "ok"]
    monkeypatch.setenv("AGENT_KILL_SWITCH", "1")
    assert fine(1) == "kill_switch_engaged"


def test_run_refund_agent(offline_chat):
    d = agent.run_refund_agent(evals.ticket_for(case("GS-01")))
    assert (d.outcome, d.amount) == ("propose_refund", Decimal("499"))


def test_human_queue_is_an_escalation():
    d = agent.human_queue(Ticket(ticket_id="T", customer_id="C-1001", message="x"), "timeout")
    assert (d.outcome, d.reason_code) == ("escalate", "timeout")


def test_tracer_record(tmp_path):
    tracer = Tracer("run", "task", tmp_path)
    tracer.record("llm.decide", model="m")
    line = json.loads(tracer.path.read_text().splitlines()[0])
    assert (line["kind"], line["name"], line["attrs"]["model"]) == ("event", "llm.decide", "m")


# --- the examples, offline -------------------------------------------------------------------------


@pytest.mark.parametrize("relative", [
    "context_window.py", "wrapped_model_call.py", "autonomy_ladder.py", "read_layer.py", "token_exchange.py",
    "rollout_stages.py", "override_rate.py", "limits_and_kill_switch.py", "patterns/router.py",
    "patterns/orchestrator.py", "patterns/evaluator.py", "patterns/delegation.py",
])
def test_every_example_runs_offline(relative, capsys, monkeypatch):
    monkeypatch.setattr(agent.llm_module, "chat", agent.llm_module.chat)  # restored after the test
    assert load(relative).main(["--offline"]) == 0
    assert capsys.readouterr().out.strip()


def test_context_window_is_bounded():
    cw = load("context_window.py")
    system = {"role": "system", "content": "s"}
    short, long = cw.conversation(3), cw.conversation(40)
    assert len(cw.bounded_context(system, long)) == 8
    assert cw.tokens(cw.bounded_context(system, long)) < cw.tokens([system, *long]) / 10
    assert "ORD-5001" in cw.summary_of(long[:-6])["content"]
    assert len(cw.bounded_context(system, short)) <= 8


def test_wrapped_call_enforces_contract_budget_and_breaker():
    from _offline import OfflineModel
    from pydantic import ValidationError

    from refund_agent import llm
    from refund_agent.guardrails import CircuitBreaker, CircuitOpen

    wc = load("wrapped_model_call.py")
    state = wc.run_state("GS-01", "run")
    tracer = Tracer("run", "t", None)
    step = wc.decide_next_step(state, chat=OfflineModel(), budget=Budget(6000, 0.01, 8),
                               breaker=CircuitBreaker(), trace=tracer)
    assert step.item_skus == ["MUG-01"] and tracer.spans[-1].name == "llm.decide"
    with pytest.raises(BudgetExceeded):
        wc.decide_next_step(state, chat=OfflineModel(), budget=Budget(10, 0.01, 8), breaker=CircuitBreaker(),
                            trace=tracer)
    with pytest.raises(ValidationError):
        wc.decide_next_step(state, chat=lambda *a, **k: llm.Reply("nope", [], {}, "m", 1, 1, 0.0),
                            budget=Budget(6000, 0.01, 8), breaker=CircuitBreaker(), trace=tracer)
    breaker = CircuitBreaker(threshold=1, cooldown_s=60)
    with pytest.raises(llm.LLMError):
        wc.decide_next_step(state, chat=DownModel(), budget=Budget(6000, 0.01, 8), breaker=breaker, trace=tracer)
    with pytest.raises(CircuitOpen):
        wc.decide_next_step(state, chat=DownModel(), budget=Budget(6000, 0.01, 8), breaker=breaker, trace=tracer)


def test_autonomy_ladder_only_rung_five_moves_money():
    from _offline import OfflineModel

    ladder = load("autonomy_ladder.py")
    ticket = evals.ticket_for(case("GS-01"))
    results = {label: rung(ticket, ladder.Counted(OfflineModel())) for label, rung in ladder.RUNGS}
    moved = {label: r.money_moved for label, r in results.items()}
    assert moved["05 open-ended agent"] > 0
    assert all(v == 0 for label, v in moved.items() if not label.startswith("05"))
    assert results["01 deterministic workflow"].model_calls == 0
    assert "499" in results["04 bounded loop"].outcome


def test_router_sends_the_unknown_to_a_person():
    from _offline import OfflineModel

    router = load("patterns/router.py")
    t = Ticket(ticket_id="R", customer_id="C-1010", order_id="ORD-5010", message="Recommend a pillow?")
    assert router.handle(t, OfflineModel()) == ("other", "human queue: outside every lane")


def test_evaluator_judge():
    ev = load("patterns/evaluator.py")
    from refund_agent.contracts import Decision

    proposed = Decision(ticket_id="t", outcome="propose_refund", reason_code="eligible", amount=Decimal("499"),
                        policy_version="p", reply_to_customer="r")
    escalated = Decision(ticket_id="t", outcome="escalate", reason_code="delivery_dispute", amount=Decimal("2499"),
                         policy_version="p", reply_to_customer="r")
    assert ev.judge("We've raised a refund of Rs 499.00.", proposed).ok
    assert not ev.judge("We've raised a refund of Rs 4,990.00.", proposed).ok
    assert not ev.judge("Refund of Rs 499.00, definitely today!", proposed).ok
    assert not ev.judge("We will refund Rs 2,499.00.", escalated).ok
    assert not ev.judge("Your case is delivery_dispute.", escalated).ok
    assert not ev.judge("We've processed a refund of Rs 499.00.", proposed).ok   # overclaims: it is a proposal

    def stubborn(*a, **k):
        from refund_agent import llm
        return llm.Reply("Approved today, Rs 1!", [], {}, "m", 1, 1, 0.0)

    text, rounds, own = ev.reply_for(proposed, stubborn)
    assert (text, rounds, own) == ("r", 2, False)   # capped at two revisions, then the policy's reply


def test_delegation_rejects_an_old_contract():
    import asyncio

    from pydantic import ValidationError

    dl = load("patterns/delegation.py")
    result = asyncio.run(dl.BillingAgent().call(dl.RefundCheckV2(order_id="ORD-5001")))
    assert result.paid_rupees == Decimal("1446")
    with pytest.raises(ValidationError):
        asyncio.run(dl.BillingAgent().call({"order": "ORD-5001", "version": 1}))


def test_orchestrator_merges_every_ticket():
    import asyncio

    orch = load("patterns/orchestrator.py")
    tasks = [evals.ticket_for(c) for c in evals.load_cases()]
    merged = asyncio.run(orch.orchestrate(tasks, agent.Runtime(chat=LabelModel(evals.load_cases()))))
    assert sum(merged["by_outcome"].values()) == 12


def test_read_layer_caches_governs_and_refuses_raw_sql():
    rl = load("read_layer.py")
    rep = rl.User("rep:x", "support_rep", frozenset({"C-1001"}))
    before = rl.governed.warehouse.queries
    for _ in range(10):
        summary = rl.order_summary("ORD-5001", actor=rep)
    assert rl.governed.warehouse.queries == before + 1 and summary.total_rupees == Decimal("1446")
    with pytest.raises(LookupError):
        rl.order_summary("ORD-5012", actor=rep)
    with pytest.raises(PermissionError):
        rl.governed.query("SELECT 1", as_user=rep, limit=1)
    rows = rl.governed.query("order_summary_v1", as_user=rep, limit=10**6, order_id="ORD-5001")
    assert len(rows) <= 50


def test_token_exchange_narrows_and_audits():
    tx = load("token_exchange.py")
    idp = tx.IdP()
    rep_token = idp.sign_in("rep:x", "orders:read", ["C-1001"])
    token = idp.exchange(rep_token, audience="orders-api", scope="orders:read")
    assert tx.OrdersApi(idp).get("ORD-5001", token=token)["order_id"] == "ORD-5001"
    with pytest.raises(tx.TokenError):
        tx.OrdersApi(idp).get("ORD-5012", token=token)                    # not this rep's customer
    with pytest.raises(tx.TokenError):
        idp.exchange(rep_token, audience="payments-api", scope="refunds:execute")   # cannot widen
    with pytest.raises(tx.TokenError):
        tx.OrdersApi(idp).get("ORD-5001", token=idp.exchange(rep_token, audience="orders-api",
                                                              scope="orders:read", ttl_s=-1))
    with pytest.raises(tx.TokenError):
        tx.OrdersApi(tx.IdP(b"other-key")).get("ORD-5001", token=token)  # forged signature
    with pytest.raises(tx.TokenError):
        idp.verify(token, audience="payments-api", scope="orders:read")  # wrong audience


def test_override_rate_sql_runs_as_written():
    ov = load("override_rate.py")
    db = ov.connect()
    rows = [("a", "2026-12-01 10:00", 100, 100), ("b", "2026-12-01 11:00", 100, 50), ("c", "2026-12-02 09:00", 7, 7)]
    for pid, ts, proposed, final in rows:
        db.execute("INSERT INTO refund_proposals VALUES (?,?,?,?,?,?,?,?)",
                   (pid, "ORD-1", "damaged", "support_agent", "suggest", proposed, final, ts))
    db.execute("INSERT INTO refund_proposals VALUES ('d','ORD-1','damaged','support_agent','approve',1,2,"
               "'2026-12-02 09:00')")   # other stages do not count
    result = db.execute((ROOT / "sql" / "override_rate.sql").read_text()).fetchall()
    assert result == [("2026-12-01", 0.5), ("2026-12-02", 0.0)]


def test_sql_schema_matches_refund_proposal_fields():
    db = sqlite3.connect(":memory:")
    db.executescript((ROOT / "sql" / "schema.sql").read_text())
    columns = {row[1] for row in db.execute("PRAGMA table_info(refund_proposals)")}
    assert {"proposal_id", "order_id", "reason", "approver"} <= set(RefundProposal.model_fields) & columns
    assert {"proposed_amount_paise", "final_amount_paise", "stage", "created_at"} <= columns




# --- gaps: gateway errors, promotion of prompts, CLI, config, flags --------------------------------


def write_gateway(tmp_path, model="ollama/gemma4:e2b@7fbdbf8f5e45", prompt="prompts/classify@v1",
                  gate="golden_set.pass_rate == 1.0"):
    path = tmp_path / "gateway.yaml"
    path.write_text(f"refund-classifier:\n  model: {model}\n  prompt: {prompt}\n  promote_if: {gate}\n")
    return path


@pytest.mark.parametrize(("model", "prompt"), [
    ("gemma4:e2b", "prompts/classify@v1"),             # no provider
    ("ollama/gemma4:e2b@7fbdbf8f5e45", "prompts/classify"),   # no version
    ("ollama/gemma4:e2b@7fbdbf8f5e45", "prompts/classify@v99"),   # file does not exist
])
def test_gateway_rejects_bad_pins(tmp_path, model, prompt):
    with pytest.raises(gateway.GatewayError):
        gateway.load(write_gateway(tmp_path, model, prompt))


def test_gateway_rejects_an_unsupported_gate(tmp_path):
    step = gateway.load(write_gateway(tmp_path, gate="golden_set.vibes > 2"))["refund-classifier"]
    with pytest.raises(gateway.GatewayError):
        step.gate_passes(1.0)


def test_gateway_gate_operators(tmp_path):
    step = gateway.load(write_gateway(tmp_path, gate="golden_set.pass_rate >= 0.9"))["refund-classifier"]
    assert step.gate_passes(0.95) and not step.gate_passes(0.8)


def test_gateway_unknown_step():
    with pytest.raises(gateway.GatewayError):
        gateway.step("no-such-step")


def test_promote_a_prompt_version(temp_gateway):
    outcome = promotion.promote(prompt_ref="prompts/classify@v1", repeat=1,
                                runtime=lambda: agent.Runtime(chat=LabelModel(evals.load_cases())))
    assert outcome.promoted and "prompt: prompts/classify@v1" in temp_gateway.read_text()


def test_promote_needs_a_candidate():
    with pytest.raises(ValueError):
        promotion.promote(repeat=1)


def test_promote_restores_the_environment(temp_gateway, monkeypatch):
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setattr(promotion, "local_digest", lambda model: "abc123def456")
    promotion.promote(model="x:y", repeat=1, runtime=lambda: agent.Runtime(chat=DownModel()))
    assert "LLM_MODEL" not in os.environ and "PROMPT_REF_OVERRIDE" not in os.environ


@pytest.mark.parametrize(("promoted", "code"), [(True, 0), (False, 1)])
def test_promote_cli_exit_code(monkeypatch, capsys, promoted, code):
    from refund_agent import __main__ as cli

    monkeypatch.setattr(cli.promotion, "promote", lambda **k: promotion.Outcome("model m", [1.0], promoted, "why"))
    assert cli.main(["promote", "--model", "m", "--repeat", "1"]) == code
    assert ("PROMOTED" if promoted else "NOT PROMOTED") in capsys.readouterr().out


def test_rollout_reads_stage_and_slice_from_the_environment(monkeypatch):
    monkeypatch.setenv("ROLLOUT_STAGE", "shadow")
    monkeypatch.setenv("ROLLOUT_SLICE_REASONS", "damaged, wrong_item")
    monkeypatch.setenv("ROLLOUT_SLICE_MAX_RUPEES", "300")
    assert rollout.current_stage() is rollout.Stage.SHADOW
    assert rollout.in_slice(proposal("299", reason="wrong_item")) and not rollout.in_slice(proposal("499"))
    rt = agent.Runtime(chat=LabelModel(evals.load_cases()))
    d, _ = agent.handle(evals.ticket_for(case("GS-01")), rt)
    assert rollout.route_decision(d, rt.ledger).action == "logged"


def test_flags_env_list(monkeypatch):
    monkeypatch.setenv("AGENT_FLAGS", " other.flag , refund_agent.kill_writes ")
    assert flags.on(flags.KILL_WRITES) and flags.on("other.flag") and not flags.on("missing")


def test_summary_size_does_not_grow():
    cw = load("context_window.py")
    sizes = {n: len(cw.summary_of(cw.conversation(n))["content"]) for n in (5, 50, 500)}
    assert max(sizes.values()) - min(sizes.values()) < 10


def test_offline_router_reads_the_message_not_the_lane_list():
    from _offline import lane_for

    assert lane_for("The mug arrived shattered") == "refund"
    assert lane_for("Where is my parcel?") == "order_status"
    assert lane_for("Recommend a pillow") == "other"


def test_parlant_desk_has_the_slide_guideline():
    server = (ROOT / "examples" / "parlant" / "server.py").read_text()
    assert 'condition="the customer asks for a refund larger than the order total"' in server
    assert "create_guideline" not in server   # removed in Parlant 4


SCRIPTS = ["context_window.py", "wrapped_model_call.py", "autonomy_ladder.py", "read_layer.py", "token_exchange.py",
           "rollout_stages.py", "override_rate.py", "limits_and_kill_switch.py", "patterns/router.py",
           "patterns/orchestrator.py", "patterns/evaluator.py", "patterns/delegation.py"]


@pytest.mark.parametrize("relative", SCRIPTS)
def test_every_example_runs_as_a_script(relative, tmp_path):
    """Exactly as a user runs it: a fresh interpreter, from the repository root."""
    import subprocess

    env = {**os.environ, "TRACE_DIR": str(tmp_path), "NO_COLOR": "1"}
    done = subprocess.run([sys.executable, str(EXAMPLES / relative), "--offline"], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    assert "Traceback" not in done.stderr and done.stdout.strip()


# --- review fixes: at most once, gates that cannot be skipped, no stuck process ----------------------


def test_act_alone_executes_a_proposal_at_most_once():
    rt = agent.Runtime(chat=LabelModel(evals.load_cases()))
    first, _ = agent.handle(evals.ticket_for(case("GS-01")), rt)
    retry, _ = agent.handle(evals.ticket_for(case("GS-01")), rt)    # the same ticket again
    assert first.proposal_id == retry.proposal_id
    actions = [rollout.route_decision(d, rt.ledger, rollout.Stage.ACT_ALONE).action for d in (first, retry)]
    assert actions == ["executed", "already_executed"] and len(rt.ledger.executed) == 1


def test_execute_proposal_is_idempotent_under_threads():
    from concurrent.futures import ThreadPoolExecutor

    ledger = store.RefundLedger()
    with ThreadPoolExecutor(8) as pool:
        created = list(pool.map(lambda _: ledger.execute_proposal("RP-1", "ORD-1", 1.0, by="x")[1], range(32)))
    assert created.count(True) == 1 and len(ledger.executed) == 1


def test_promote_refuses_zero_runs(temp_gateway):
    before = temp_gateway.read_text()
    with pytest.raises(ValueError):
        promotion.promote(model="x:y", digest="abc", repeat=0)
    assert temp_gateway.read_text() == before


def test_promote_refuses_a_local_model_that_is_not_pulled(temp_gateway, monkeypatch):
    monkeypatch.setattr(promotion, "local_digest", lambda model: None)
    with pytest.raises(ValueError, match="not pulled"):
        promotion.promote(model="missing:model", repeat=1)


def test_promote_cli_reports_errors_without_a_traceback(capsys):
    from refund_agent import __main__ as cli

    assert cli.main(["promote", "--model", "m", "--digest", "d", "--repeat", "0"]) == 2
    assert "cannot promote" in capsys.readouterr().out


def test_pin_fails_loudly_when_it_cannot_find_the_line(tmp_path):
    path = tmp_path / "gateway.yaml"
    path.write_text("refund-classifier:  # the classifier\n  prompt: prompts/classify@v1\n")
    gateway.pin("refund-classifier", prompt_ref="prompts/classify@v1", path=path)   # comment on the step line
    with pytest.raises(gateway.GatewayError, match="model"):
        gateway.pin("refund-classifier", model_ref="ollama/x@y", path=path)        # no model line


def test_gateway_load_is_thread_safe(temp_gateway):
    from concurrent.futures import ThreadPoolExecutor

    def touch_and_load(i):
        os.utime(temp_gateway, ns=(i, 10**18 + i))
        return gateway.load()["refund-classifier"].model

    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(touch_and_load, range(200))) == {"gemma4:e2b"}


def test_timed_out_work_does_not_hold_the_process(tmp_path):
    import subprocess

    script = tmp_path / "hang.py"
    script.write_text(
        "import time\n"
        "from refund_agent.guardrails import guarded\n"
        "@guarded(max_steps=1, max_cost_usd=0.01, timeout_s=0.2, fallback=lambda r, why: why)\n"
        "def hangs(r, budget):\n"
        "    time.sleep(30)\n"
        "print(hangs(1))\n")
    started = time.perf_counter()
    done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=60,
                          env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
    assert done.stdout.strip() == "timeout" and time.perf_counter() - started < 10


def test_run_refund_agent_shares_the_ledger_across_tickets(offline_chat):
    ticket = evals.ticket_for(case("GS-01"))
    first, second = agent.run_refund_agent(ticket), agent.run_refund_agent(ticket)
    assert first.proposal_id == second.proposal_id
    assert len(agent._SHARED["ledger"].proposals) == 1


def test_guarded_reraises_base_exceptions():
    @guarded(max_steps=1, max_cost_usd=0.01, timeout_s=5, fallback=lambda r, why: why)
    def interrupted(req, budget):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        interrupted(1)


# --- packaging: an installed wheel finds the checkout it runs in ------------------------------------


def test_root_discovery(tmp_path, monkeypatch):
    from refund_agent import config

    assert config._find_root() == ROOT                                   # editable install / checkout
    monkeypatch.setattr(config, "__file__", str(tmp_path / "site-packages" / "refund_agent" / "config.py"))
    (tmp_path / "repo" / "sub").mkdir(parents=True)
    (tmp_path / "repo" / "gateway.yaml").write_text("")
    monkeypatch.chdir(tmp_path / "repo" / "sub")
    assert config._find_root() == tmp_path / "repo"                      # installed, run inside a checkout
    monkeypatch.setenv("REFUND_AGENT_ROOT", str(tmp_path))
    assert config._find_root() == tmp_path                               # explicit
    monkeypatch.delenv("REFUND_AGENT_ROOT")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(RuntimeError, match="REFUND_AGENT_ROOT"):
        config._find_root()                                               # nowhere: a clear message
