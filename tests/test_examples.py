"""The Parlant demo runs in the core environment and only points at code that exists."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_demo():
    spec = importlib.util.spec_from_file_location("parlant_demo", ROOT / "examples" / "parlant" / "demo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # the demo talks to Parlant over HTTP: no parlant import needed
    return module


def test_demo_imports_without_parlant():
    demo = load_demo()
    assert demo.FITS and demo.NOT_FITS


def test_every_handled_by_path_exists():
    demo = load_demo()
    for _, _, instead in demo.NOT_FITS:
        for token in instead.replace(",", " ").split():
            if "/" in token and "." in token.split("/")[-1]:
                assert (ROOT / token).exists(), f"the demo points at a missing file: {token}"


def test_server_never_decides_amounts():
    """The Parlant layer hands every decision to the bounded agent."""
    server = (ROOT / "examples" / "parlant" / "server.py").read_text()
    assert "agent.handle" in server
    assert "policy.decide" not in server and "Decimal(" not in server
