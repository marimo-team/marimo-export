from __future__ import annotations

import ast
from pathlib import Path


def test_notebook_host_runs_in_its_own_python_environment() -> None:
    package = Path(__file__).parents[1] / "src" / "marimo_export"
    imports = []
    for source in sorted(package.rglob("*.py")):
        tree = ast.parse(source.read_bytes(), filename=str(source))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [name.name for name in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules = [node.module]
            else:
                continue
            imports.extend(
                f"{source.relative_to(package)}:{node.lineno}: {module}"
                for module in modules
                if module.partition(".")[0] == "marimo"
            )
    assert imports == []
