"""Pins for model-backed steps, read from gateway.yaml: which model snapshot, which prompt version,
and the golden-set gate a change must pass before it is promoted.

    refund-classifier:
      model:  ollama/gemma4:e2b@7fbdbf8f5e45      # provider/tag@digest
      prompt: prompts/classify@v1                 # prompts/classify/v1.txt
      promote_if: golden_set.pass_rate == 1.0

A model or prompt change is a deploy like any other: it goes through `make promote`, which runs
the golden set against the candidate and rewrites the pin only if the gate holds.
"""

from __future__ import annotations

import hashlib
import operator
import re
import threading
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

from .config import ROOT

GATEWAY_FILE = ROOT / "gateway.yaml"
_MODEL_REF = re.compile(r"^(?P<provider>[\w.-]+)/(?P<model>[^@\s]+)(?:@(?P<digest>[0-9a-f]+))?$")
_PROMPT_REF = re.compile(r"^(?P<path>[\w./-]+)@(?P<version>v\d+)$")
_GATE = re.compile(r"^golden_set\.pass_rate\s*(?P<op>==|>=|>)\s*(?P<value>[0-9.]+)$")
_OPS = {"==": operator.eq, ">=": operator.ge, ">": operator.gt}


class GatewayError(ValueError):
    pass


@dataclass(frozen=True)
class Step:
    name: str
    provider: str
    model: str
    digest: str
    prompt_ref: str
    prompt_path: Path
    promote_if: str

    @property
    def model_ref(self) -> str:
        return f"{self.provider}/{self.model}@{self.digest}" if self.digest else f"{self.provider}/{self.model}"

    def prompt(self) -> str:
        return _read_prompt(self.prompt_path)

    def prompt_sha(self) -> str:
        return hashlib.sha256(self.prompt().encode()).hexdigest()[:12]

    def gate_passes(self, pass_rate: float) -> bool:
        match = _GATE.match(self.promote_if.strip())
        if not match:
            raise GatewayError(f"{self.name}: unsupported promote_if {self.promote_if!r}")
        return _OPS[match["op"]](pass_rate, float(match["value"]))


def _read_prompt(path: Path) -> str:
    return _read_prompt_at(path, path.stat().st_mtime_ns)


@cache
def _read_prompt_at(path: Path, mtime_ns: int) -> str:
    text = path.read_text()
    return text[:-1] if text.endswith("\n") else text  # files end with a newline; prompts do not


_CACHE: dict[tuple[Path, int], dict[str, Step]] = {}
_LOCK = threading.Lock()   # evals and the Parlant server read the gateway from several threads


def load(path: Path | None = None) -> dict[str, Step]:
    path = path or GATEWAY_FILE
    key = (path, path.stat().st_mtime_ns)
    with _LOCK:
        if key not in _CACHE:
            _CACHE.clear()
            _CACHE[key] = _parse(path)
        return _CACHE[key]


def _parse(path: Path) -> dict[str, Step]:
    raw = yaml.safe_load(path.read_text()) or {}
    steps = {}
    for name, spec in raw.items():
        model = _MODEL_REF.match(str(spec.get("model", "")).strip())
        prompt = _PROMPT_REF.match(str(spec.get("prompt", "")).strip())
        if not model or not prompt:
            raise GatewayError(f"{name}: model must be provider/tag@digest and prompt path@vN")
        prompt_path = ROOT / prompt["path"] / f"{prompt['version']}.txt"
        if not prompt_path.is_file():
            raise GatewayError(f"{name}: prompt file {prompt_path.relative_to(ROOT)} does not exist")
        steps[name] = Step(name, model["provider"], model["model"], model["digest"] or "",
                           spec["prompt"], prompt_path, str(spec.get("promote_if", "golden_set.pass_rate == 1.0")))
    return steps


def active_prompt(name: str = "refund-classifier") -> tuple[str, str]:
    """(prompt ref, prompt text) in force: the pinned one, or a candidate under evaluation.

    PROMPT_REF_OVERRIDE is set only by `make promote` while it runs the golden set on a candidate.
    """
    import os

    override = os.getenv("PROMPT_REF_OVERRIDE")
    if not override:
        pinned = step(name)
        return pinned.prompt_ref, pinned.prompt()
    match = _PROMPT_REF.match(override.strip())
    if not match:
        raise GatewayError(f"PROMPT_REF_OVERRIDE must look like path@vN, got {override!r}")
    path = ROOT / match["path"] / f"{match['version']}.txt"
    if not path.is_file():
        raise GatewayError(f"prompt file {path.relative_to(ROOT)} does not exist")
    return override, _read_prompt(path)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def step(name: str = "refund-classifier") -> Step:
    try:
        return load()[name]
    except KeyError:
        raise GatewayError(f"{name} is not defined in gateway.yaml") from None


def pin(name: str, *, model_ref: str | None = None, prompt_ref: str | None = None, path: Path | None = None) -> None:
    """Rewrite one step's model or prompt line in place, keeping comments and layout."""
    path = path or GATEWAY_FILE
    text, out, inside = path.read_text(), [], False
    changed = set()
    for line in text.splitlines(keepends=True):
        if re.match(rf"^{re.escape(name)}:\s*(#.*)?$", line):
            inside = True
        elif re.match(r"^[^\s#]", line):
            inside = False
        if inside and model_ref and re.match(r"^\s+model:", line):
            line = re.sub(r"(model:\s*)\S+", lambda m: m.group(1) + model_ref, line, count=1)
            changed.add("model")
        if inside and prompt_ref and re.match(r"^\s+prompt:", line):
            line = re.sub(r"(prompt:\s*)\S+", lambda m: m.group(1) + prompt_ref, line, count=1)
            changed.add("prompt")
        out.append(line)
    wanted = {k for k, v in (("model", model_ref), ("prompt", prompt_ref)) if v}
    if wanted - changed:
        raise GatewayError(f"{name}: could not find the {', '.join(sorted(wanted - changed))} line to rewrite")
    path.write_text("".join(out))
