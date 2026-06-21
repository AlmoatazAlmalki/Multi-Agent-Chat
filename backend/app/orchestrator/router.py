"""Routing primitives for the Manager.

Step 2 provides only the trivial mapping (a message in an agent room goes to that agent; a message
in the user/manager thread goes to the Manager). Step 3 replaces `decide_target` with real
intent-based routing and adds the agent-to-agent handoff loop guarded by conversations.hop_count.
"""
from __future__ import annotations

# Per-role "working" status used while an agent takes a turn (drives UI status pills).
WORKING_STATUS = {
    "manager": "thinking",
    "planner": "planning",
    "architect": "thinking",
    "coder": "coding",
    "qa": "reviewing",
}


def decide_target(thread_kind: str, agent_role: str | None) -> str:
    """Trivial Step-2 routing. Returns the agent role that should handle the message."""
    if thread_kind == "agent_room" and agent_role:
        return agent_role
    return "manager"
