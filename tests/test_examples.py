"""The Parlant showcase runs in the core environment and only points at code that exists."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_showcase():
    spec = importlib.util.spec_from_file_location("parlant_showcase", ROOT / "examples" / "parlant" / "showcase.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # imports must not need parlant itself
    return module


def test_showcase_imports_without_parlant():
    showcase = load_showcase()
    assert showcase.FITS and showcase.NOT_FITS


def test_every_handled_by_path_exists():
    showcase = load_showcase()
    for _, _, instead in showcase.NOT_FITS:
        for token in instead.replace(",", " ").split():
            if "/" in token and "." in token.split("/")[-1]:
                assert (ROOT / token).exists(), f"showcase points at a missing file: {token}"


def test_server_never_decides_amounts():
    """The Parlant layer hands every decision to the bounded agent."""
    server = (ROOT / "examples" / "parlant" / "server.py").read_text()
    assert "agent.handle" in server
    assert "policy.decide" not in server and "Decimal(" not in server
