from __future__ import annotations

from pathlib import Path

import agent_plugins
import marimo_export.agent as export_agent

_ROOT = Path(__file__).parents[3]
_PLUGIN_FILES = {
    "plugin.json",
    "skills/notebook-to-static-app/SKILL.md",
    "skills/notebook-to-static-app/agents/openai.yaml",
    "skills/notebook-to-static-app/assets/app/.gitignore",
    "skills/notebook-to-static-app/assets/app/index.html",
    "skills/notebook-to-static-app/assets/app/plan.yaml",
    "skills/notebook-to-static-app/assets/app/pnpm-workspace.yaml",
    "skills/notebook-to-static-app/assets/app/src/main.ts",
    "skills/notebook-to-static-app/assets/app/src/style.css",
    "skills/notebook-to-static-app/assets/app/src/vite-env.d.ts",
    "skills/notebook-to-static-app/assets/app/tsconfig.json",
    "skills/notebook-to-static-app/assets/app/vite.config.ts",
    "skills/notebook-to-static-app/references/contracts.md",
    "skills/notebook-to-static-app/references/workflow.md",
    "skills/notebook-to-static-app/scripts/scaffold_app.py",
}


def test_agent_plugin_exposes_the_packaged_static_app_skill() -> None:
    plugin = export_agent.agent_plugin()
    skill = export_agent.agent_skill()

    assert plugin.manifest.name == "marimo-export"
    assert skill in plugin.skills
    assert skill.path.name == "notebook-to-static-app"
    assert (skill / "SKILL.md").is_file()
    assert (skill / "agents" / "openai.yaml").is_file()
    assert (skill / "references" / "contracts.md").is_file()
    assert (skill / "references" / "workflow.md").is_file()
    assert (skill / "scripts" / "scaffold_app.py").is_file()
    assert (skill / "assets" / "app" / "src" / "main.ts").is_file()
    assert skill.frontmatter.splitlines()[0] == "name: notebook-to-static-app"
    assert {path.relative_to(plugin.path).as_posix() for path in plugin.files} == _PLUGIN_FILES


def test_agent_plugin_build_plan_contains_only_authored_resources() -> None:
    plan = agent_plugins.build_plan(_ROOT / "packages/python")

    assert {mapping.target.as_posix() for mapping in plan.files} == _PLUGIN_FILES
