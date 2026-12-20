"""Who the agent acts as. Least privilege: it can read and propose, never move money."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Principal:
    agent_id: str
    on_behalf_of: str
    scopes: frozenset[str] = field(default_factory=frozenset)

    def can(self, scope: str) -> bool:
        return scope in self.scopes


# The agent works a ticket on behalf of the support agent who owns the queue. It is not a
# service account with the keys to the store: no refunds:execute, no access to other queues.
REFUND_ASSISTANT = Principal(
    agent_id="agent:refund-assistant@v1",
    on_behalf_of="support-queue:refunds-in",
    scopes=frozenset({"orders:read", "customers:read", "refunds:propose"}),
)
