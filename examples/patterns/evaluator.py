"""Slide 13, evaluator + optimizer: accuracy on hard cases; cost on every case, so cap the loop.

    for _ in range(2):                  # cap it
        if (v := judge(draft, decision)).ok: break
        draft = revise(draft, v.notes)

The model drafts a friendly reply for a decision; a deterministic judge checks it (exact amount,
no promises, no internal codes); the model revises with the judge's notes, at most twice. If it
still fails, the policy's rendered reply is used. Run: python examples/patterns/evaluator.py   (--offline: no model)
"""

from __future__ import annotations

import sys
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(EXAMPLES), str(EXAMPLES.parent / "src")]

import re  # noqa: E402
from dataclasses import dataclass, field  # noqa: E402
from typing import Any  # noqa: E402

from _offline import chat_for  # noqa: E402

from refund_agent import agent, evals  # noqa: E402
from refund_agent.contracts import Decision  # noqa: E402
from refund_agent.ui import c, rule  # noqa: E402

PROMISES = re.compile(r"\b(guarantee|definitely|today|immediately|instantly|approved)\b", re.I)
CODES = re.compile(r"\b[a-z]+_[a-z_]+\b")
DONE = re.compile(r"\b(processed|issued|completed|has been refunded|refunded to)\b", re.I)


@dataclass
class Verdict:
    ok: bool
    notes: list[str] = field(default_factory=list)


def judge(text: str, d: Decision) -> Verdict:
    notes = []
    amounts = re.findall(r"Rs\.? ?([\d,]+(?:\.\d{2})?)", text)
    refund = d.amount if d.outcome == "propose_refund" else None   # escalations carry an amount for staff only
    if refund is not None and f"{refund:,.2f}" not in [a if "." in a else a + ".00" for a in amounts]:
        notes.append(f"state the refund amount exactly as Rs {refund:,.2f}")
    if refund is None and amounts:
        notes.append("do not mention any amount: no refund has been proposed")
    if d.outcome == "propose_refund" and DONE.search(text):
        notes.append("the refund is raised for approval, not processed yet: do not say it is done")
    if PROMISES.search(text):
        notes.append("make no promises about approval or timing")
    if CODES.search(text):
        notes.append("do not show internal codes")
    if len(text) > 400:
        notes.append("keep it under 400 characters")
    return Verdict(not notes, notes)


WRITER = ("You write one short, warm message to a customer of an online store. Reply with the message text only: "
          "one message, no options, no headings, no quotes, at most 300 characters. Write amounts as 'Rs 1,234.00'.")


def draft(d: Decision, chat: Any) -> str:
    facts = f"outcome {d.outcome}" + (f", refund amount Rs {d.amount:,.2f}" if d.outcome == "propose_refund" else "")
    prompt = f"Facts: {facts}. Say the same as this approved wording, in your own words: {d.reply_to_customer}"
    return chat([{"role": "system", "content": WRITER}, {"role": "user", "content": prompt}]).content.strip()


def revise(text: str, notes: list[str], d: Decision, chat: Any) -> str:
    prompt = (f"Rewrite this message. Fix: {'; '.join(notes)}. Approved wording: {d.reply_to_customer}\n"
              f"Message: {text}")
    return chat([{"role": "system", "content": WRITER}, {"role": "user", "content": prompt}]).content.strip()


def reply_for(d: Decision, chat: Any) -> tuple[str, int, bool]:
    text, rounds = draft(d, chat), 0
    for _ in range(2):                  # cap it
        if (v := judge(text, d)).ok:
            return text, rounds, True
        text, rounds = revise(text, v.notes, d, chat), rounds + 1
    return (text, rounds, True) if judge(text, d).ok else (d.reply_to_customer, rounds, False)


def main(argv: list[str] | None = None) -> int:
    chat = chat_for("--offline" in (argv if argv is not None else sys.argv[1:]))
    print(rule("evaluator + optimizer"))
    for case_id in ("GS-01", "GS-12"):
        case = next(x for x in evals.load_cases() if x["id"] == case_id)
        d, _ = agent.handle(evals.ticket_for(case), agent.Runtime(chat=chat))
        text, rounds, own = reply_for(d, chat)
        source = "model draft" if own else "fallback to the policy's reply"
        print(f"  {case_id} {d.outcome}: {rounds} revision(s), {c(source, 'green' if own else 'yellow')}")
        print(f"    {' '.join(text.split())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
