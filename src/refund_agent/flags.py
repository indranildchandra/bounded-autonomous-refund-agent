"""Runtime switches an operator can flip without a deploy.

A flag is on when it is listed in AGENT_FLAGS (comma-separated) or on its own line in a
.flags file at the repository root, for example:

    echo refund_agent.kill_writes >> .flags     # stop every write; reads and replies continue
"""

from __future__ import annotations

import os

from .config import ROOT

FLAGS_FILE = ROOT / ".flags"
KILL_WRITES = "refund_agent.kill_writes"


def on(name: str) -> bool:
    from_env = {f.strip() for f in os.getenv("AGENT_FLAGS", "").split(",") if f.strip()}
    from_file = set(FLAGS_FILE.read_text().split()) if FLAGS_FILE.is_file() else set()
    return name in from_env | from_file
