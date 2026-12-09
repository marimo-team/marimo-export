"""Validate the installed Python reader, host client, CLI, and Agent Plugin."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tarfile
import tempfile
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

_AGENT_PLUGIN_FILES = {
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


def main(expected_version: str | None = None, browser_package: Path | None = None) -> None:
    source_requires_python, project_requirements = _source_project()
    package_version = metadata.version("marimo-export")
    if expected_version is not None and package_version != expected_version:
        raise RuntimeError(
            f"Installed marimo-export {package_version} does not match expected {expected_version}"
        )
    requirements = {Requirement(value) for value in metadata.requires("marimo-export") or []}
    requires_python = metadata.metadata("marimo-export")["Requires-Python"]
    if SpecifierSet(requires_python) != SpecifierSet(source_requires_python):
        raise RuntimeError(
            "marimo-export wheel must preserve the Python range from packages/python/pyproject.toml"
        )
    if Requirement(project_requirements["agent-plugins"]) not in requirements:
        raise RuntimeError("marimo-export wheel must declare its Agent Plugin dependency")

    dist = metadata.distribution("marimo-export")
    if any(point.group.startswith("marimo.") for point in dist.entry_points):
        raise RuntimeError("The package registered code inside the external notebook runtime.")
    if any(requirement.name == "marimo" for requirement in requirements):
        raise RuntimeError("The host client wheel depends on the notebook runtime.")

    from marimo_export import RecordingPlan, is_text, negotiate, open_recording, record_notebook
    from marimo_export import agent as export_agent
    from marimo_export.host import (
        HostAdapter,
        SubprocessLauncher,
        discover_hosts,
        read_program_source,
        register_adapter,
    )
    from marimo_export.host.marimo import MarimoAdapter

    if not callable(record_notebook) or not callable(RecordingPlan.from_file):
        raise RuntimeError("The wheel must provide the standalone recording API.")
    if not callable(register_adapter) or not isinstance(MarimoAdapter(), HostAdapter):
        raise RuntimeError("The wheel must expose the host adapter SPI and built-in MarimoAdapter.")
    if not callable(SubprocessLauncher):
        raise RuntimeError("The wheel must expose SubprocessLauncher.")
    if "marimo" in sys.modules:
        raise RuntimeError("The host client imported the notebook runtime.")
    if browser_package is not None:
        with tarfile.open(browser_package, "r:gz") as archive:
            resource = archive.extractfile("package/dist/read-program.py")
            if resource is None or resource.read() != read_program_source().encode("utf-8"):
                raise RuntimeError("The Python wheel and npm package ship different read programs.")

    fixture = Path(__file__).resolve().parents[3] / "protocols/recording/fixtures/report"
    recording = open_recording(fixture)
    recording.verify()
    total = recording.state("weekly").read("total", accept=["application/json"])
    if total.bytes != b"42" or not is_text(total.mimetype):
        raise RuntimeError("The installed recording reader returned the wrong value.")
    if negotiate(["*/*"], ["application/json", "*/*"]) != 1:
        raise RuntimeError("The installed negotiate chose the wrong offer.")

    plugin = export_agent.agent_plugin()
    if plugin.manifest.name != "marimo-export" or plugin.manifest.issues:
        raise RuntimeError("marimo-export wheel contains an invalid Agent Plugin")
    installed_plugin_files = {path.relative_to(plugin.path).as_posix() for path in plugin.files}
    if installed_plugin_files != _AGENT_PLUGIN_FILES:
        raise RuntimeError("marimo-export wheel contains an unexpected Agent Plugin file inventory")
    skill = export_agent.agent_skill()
    with tempfile.TemporaryDirectory() as directory:
        if discover_hosts(directory=Path(directory)):
            raise RuntimeError("host discovery returned a host for an empty directory")
    _verify_installed_scaffold(skill.path, package_version)
    _verify_installed_cli(package_version)


def _verify_installed_cli(package_version: str) -> None:
    command = Path(sys.executable).with_name(
        "marimo-export.exe" if sys.platform == "win32" else "marimo-export"
    )
    subprocess.run([str(command), "--help"], stdout=subprocess.DEVNULL, check=True, timeout=30)
    version = subprocess.run(
        [str(command), "--version"],
        stdout=subprocess.PIPE,
        text=True,
        check=True,
        timeout=30,
    )
    if version.stdout.strip() != f"marimo-export {package_version}":
        raise RuntimeError(f"Unexpected marimo-export version output: {version.stdout.strip()}")


def _source_project() -> tuple[str, dict[str, str]]:
    path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with path.open("rb") as stream:
        project = tomllib.load(stream)["project"]
    if not isinstance(project, dict):
        raise RuntimeError(f"invalid Python project metadata in {path}")
    dependencies = project.get("dependencies")
    requires_python = project.get("requires-python")
    if not isinstance(dependencies, list) or not all(
        isinstance(requirement, str) for requirement in dependencies
    ):
        raise RuntimeError(f"invalid Python dependencies in {path}")
    if not isinstance(requires_python, str):
        raise RuntimeError(f"invalid Python range in {path}")
    return (
        requires_python,
        {Requirement(requirement).name: requirement for requirement in dependencies},
    )


def _verify_installed_scaffold(skill: Path, package_version: str) -> None:
    script = skill / "scripts/scaffold_app.py"
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        notebook = root / "report.py"
        notebook.write_text("summary = {'status': 'ready'}\n", encoding="utf-8")
        output = root / "app"
        completed = subprocess.run(
            [
                sys.executable,
                str(script),
                "--notebook",
                str(notebook),
                "--output",
                str(output),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(f"installed Agent Skill scaffold failed: {completed.stderr.strip()}")
        browser = json.loads((output / "package.json").read_text(encoding="utf-8"))
        expected_python = f"marimo-export=={package_version}"
        expected_browser = package_version
        if ".dev" in package_version:
            release, build = package_version.split(".dev")
            base, _, pull = release.partition("a")
            npm = f"{base}-pr.{pull}.{build}" if pull else f"{base}-dev.{build}"
            downloads = "https://github.com/marimo-team/marimo-export/releases/download/preview"
            wheel = f"{downloads}/marimo_export-{package_version}-py3-none-any.whl"
            expected_python = f"marimo-export @ {wheel}"
            expected_browser = f"{downloads}/marimo-team-marimo-export-{npm}.tgz"
        if browser["dependencies"]["@marimo-team/marimo-export"] != expected_browser:
            raise RuntimeError("installed scaffold must pin the matching browser package")
        with (output / "pyproject.toml").open("rb") as stream:
            python = tomllib.load(stream)
        if python["project"]["dependencies"] != ["marimo", expected_python]:
            raise RuntimeError("installed scaffold must pin the matching Python package")
        if SpecifierSet(python["project"]["requires-python"]) != SpecifierSet(">=3.11,<3.15"):
            raise RuntimeError("installed scaffold must target the producer Python range")
        if (output / "vendor").exists():
            raise RuntimeError("installed scaffold must use published packages")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-version")
    parser.add_argument("--browser-package", type=Path)
    args = parser.parse_args()
    main(args.expected_version, args.browser_package)
