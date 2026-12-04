from __future__ import annotations

import ast
import re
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


def test_host_package_is_used_through_its_public_modules() -> None:
    package = Path(__file__).parents[1] / "src" / "marimo_export"
    imports = []
    for source in sorted(package.rglob("*.py")):
        relative = source.relative_to(package)
        if relative.parts[0] == "host":
            continue
        # A module's package is its directory, for __init__.py and other files alike.
        parent = ["marimo_export", *relative.parent.parts]
        tree = ast.parse(source.read_bytes(), filename=str(source))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [name.name for name in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = parent[: len(parent) - node.level + 1] if node.level else []
                module = ".".join([*base, *(node.module.split(".") if node.module else [])])
                # `from marimo_export.host import _client` imports a submodule.
                modules = [module, *(f"{module}.{name.name}" for name in node.names)]
            else:
                continue
            imports.extend(
                f"{relative}:{node.lineno}: {module}"
                for module in modules
                if module.split(".")[:2] == ["marimo_export", "host"]
                and len(module.split(".")) > 2
                and module.split(".")[2].startswith("_")
            )
    assert imports == []


def test_installed_package_names_no_application_host_extension() -> None:
    # Application hosts plug in through registered adapters, so their operations,
    # routes, and names stay in the application's own package.
    package = Path(__file__).parents[1] / "src" / "marimo_export"
    pattern = re.compile(r"\b(studio|mori)\b", re.IGNORECASE)
    mentions = [
        f"{source.relative_to(package)}:{number}: {line.strip()}"
        for source in sorted(package.rglob("*"))
        if source.is_file() and "__pycache__" not in source.parts
        for number, line in enumerate(
            source.read_text(encoding="utf-8", errors="replace").splitlines(), 1
        )
        if pattern.search(line)
    ]
    assert mentions == []
