"""Locate the notebook-to-static-app skill installed with marimo-export."""

from __future__ import annotations

import agent_plugins


def agent_plugin() -> agent_plugins.Plugin:
    """Return this installation's agent plugin and its resources."""
    return agent_plugins.locate("marimo-export")


def agent_skill() -> agent_plugins.Skill:
    """Return the installed notebook-to-static-app skill."""
    for skill in agent_plugin().skills:
        if skill.path.name == "notebook-to-static-app":
            return skill
    raise agent_plugins.AgentPluginError("The notebook-to-static-app skill is missing.")


__all__ = ["agent_plugin", "agent_skill"]
