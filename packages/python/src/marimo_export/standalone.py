"""Record a notebook file using a declarative recording plan."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal

import msgspec

from marimo_export._config_file import load_config
from marimo_export.delivery import preflight_recording_destination
from marimo_export.errors import SpecError
from marimo_export.host import HostClient, LaunchOptions, open_host
from marimo_export.host.experimental import HostAdapter, HostDrivers
from marimo_export.operation import export, settled
from marimo_export.recorder import record
from marimo_export.recording import Recording, RecordingLimits
from marimo_export.spec import StateSpace
from marimo_export.values import ReadSpec, Rules, Size, Transform
from marimo_export.wire import portable_json

if TYPE_CHECKING:
    from typing_extensions import Unpack


class _Read(msgspec.Struct, forbid_unknown_fields=True):
    variable: str
    pointer: str = ""
    transform: str | None = None
    accept: tuple[str, ...] = ()
    size: dict[str, float] | None = None


class _PlanFile(msgspec.Struct, forbid_unknown_fields=True):
    default_state: str | None = None
    states: dict[str, dict[str, Any]] = msgspec.field(default_factory=dict)
    matrix: dict[str, list[Any]] = msgspec.field(default_factory=dict)
    reads: dict[str, _Read] = msgspec.field(default_factory=dict)
    rules: tuple[str, ...] = ()
    outputs: Literal["all"] | tuple[str, ...] = "all"
    ordinary: tuple[str, ...] = ()
    widgets: bool | None = None
    include_code: bool = False
    limits: dict[str, int] = msgspec.field(default_factory=dict)


@dataclass(frozen=True, slots=True, kw_only=True)
class RecordingPlan:
    """State space, named reads, session rules, output selection and budgets for a recording."""

    states: StateSpace | None = None
    reads: Mapping[str, ReadSpec] = field(default_factory=dict)
    rules: tuple[Rules, ...] = ()
    outputs: Literal["all"] | tuple[str, ...] = "all"
    ordinary: tuple[str, ...] = ()
    widgets: bool | None = None
    include_code: bool = False
    limits: RecordingLimits = field(default_factory=RecordingLimits)

    def __post_init__(self) -> None:
        if self.states is not None and not isinstance(self.states, StateSpace):
            raise TypeError("states must be a StateSpace.")
        if not isinstance(self.reads, Mapping) or any(
            not isinstance(name, str) or not name or not isinstance(read, ReadSpec)
            for name, read in self.reads.items()
        ):
            raise TypeError("reads must map nonempty names to ReadSpec instances.")
        object.__setattr__(self, "reads", MappingProxyType(dict(self.reads)))
        if isinstance(self.rules, Rules) or any(not isinstance(item, Rules) for item in self.rules):
            raise TypeError("rules must be a sequence of Rules.")
        object.__setattr__(self, "rules", tuple(self.rules))
        if self.outputs != "all":
            object.__setattr__(self, "outputs", _names(self.outputs, "outputs"))
        object.__setattr__(self, "ordinary", _names(self.ordinary, "ordinary"))
        if self.widgets is not None and not isinstance(self.widgets, bool):
            raise TypeError("widgets must be a boolean or None.")
        if not isinstance(self.include_code, bool):
            raise TypeError("include_code must be a boolean.")
        if not isinstance(self.limits, RecordingLimits):
            raise TypeError("limits must be a RecordingLimits.")

    @classmethod
    def from_file(cls, path: str | os.PathLike[str]) -> RecordingPlan:
        """Load a strict JSON or YAML recording plan.

        Rules files and transform files resolve relative to the plan's folder.
        """
        folder = Path(path).parent
        try:
            value = portable_json(load_config(path, label="recording plan"), "recording plan")
            if not isinstance(value, dict):
                raise SpecError("A recording plan must be an object.")
            parsed = msgspec.convert(value, type=_PlanFile, strict=True)
            states = None
            if {"default_state", "states", "matrix"}.intersection(value):
                if parsed.default_state is None:
                    raise ValueError("A plan with states or a matrix must name default_state.")
                states = StateSpace(
                    default_state=parsed.default_state, states=parsed.states, matrix=parsed.matrix
                )
            return cls(
                states=states,
                reads={
                    name: ReadSpec(
                        read.variable,
                        read.pointer,
                        None
                        if read.transform is None
                        else _transform_reference(read.transform, folder),
                        read.accept,
                        Size(**read.size) if read.size is not None else None,
                    )
                    for name, read in parsed.reads.items()
                },
                rules=tuple(Rules.from_file(folder / rules) for rules in parsed.rules),
                outputs=parsed.outputs,
                ordinary=parsed.ordinary,
                widgets=parsed.widgets,
                include_code=parsed.include_code,
                limits=RecordingLimits(**parsed.limits),
            )
        except (OSError, TypeError, ValueError) as error:
            raise SpecError(f"Invalid recording plan {path}: {error}") from error

    async def record(
        self,
        host: HostClient,
        notebook_id: str,
        destination: str | os.PathLike[str],
        *,
        replace: bool = False,
        restore: bool = True,
        adapters: Iterable[HostAdapter] = (),
        drivers: HostDrivers | None = None,
    ) -> Recording:
        """Apply this plan to an initialized host notebook through the resolved drivers."""
        return await record(
            host,
            notebook_id,
            destination,
            states=self.states,
            reads=self.reads,
            rules=self.rules,
            outputs=self.outputs,
            ordinary=self.ordinary,
            widgets=self.widgets,
            include_code=self.include_code,
            limits=self.limits,
            replace=replace,
            restore=restore,
            adapters=adapters,
            drivers=drivers,
        )


_TRANSFORM_FILE = re.compile(r"(?P<file>.+\.py):(?P<call>[A-Za-z_][A-Za-z0-9_]*)")


def _transform_reference(text: str, folder: Path) -> Transform:
    """Return the transform that `file.py:function` names in `folder`, or an inline expression."""
    reference = _TRANSFORM_FILE.fullmatch(text)
    if reference is None:
        return Transform(text)
    return Transform.from_file(folder / reference["file"], reference["call"])


def _names(values: Sequence[str], label: str) -> tuple[str, ...]:
    if isinstance(values, str) or not isinstance(values, Sequence):
        raise TypeError(f"{label} must be an array of names.")
    names = tuple(values)
    if any(not isinstance(name, str) or not name for name in names) or len(set(names)) != len(
        names
    ):
        raise ValueError(f"{label} must contain distinct, nonempty names.")
    return names


def _notebook_file(path: str | os.PathLike[str]) -> Path:
    source = Path(path).expanduser()
    if source.is_dir():
        raise ValueError(f"Select a notebook file in {source}.")
    return source


async def record_notebook(
    notebook: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    plan: RecordingPlan | None = None,
    replace: bool = False,
    adapters: Iterable[HostAdapter] = (),
    drivers: HostDrivers | None = None,
    **launch: Unpack[LaunchOptions],
) -> Recording:
    """Run a private copy of a notebook, record it, and close the owned host.

    `launch` takes the `open_host` launch options, including `launcher`.
    `adapters` and `drivers` bind the host's capability drivers. Host
    requests time out after 60 seconds unless `timeout` is given.
    """
    if plan is not None and not isinstance(plan, RecordingPlan):
        raise TypeError("plan must be a RecordingPlan.")
    selected = RecordingPlan() if plan is None else plan
    source = _notebook_file(notebook)
    preflight_recording_destination(destination, replace=replace, sources=(source,))
    launch.setdefault("timeout", 60.0)

    async def own() -> Recording:
        with export(joinable=True) as reporter:
            reporter.phase("launch")
            async with open_host(
                source, copy=True, adapters=adapters, drivers=drivers, **launch
            ) as (host, (notebook_id,)):
                try:
                    reporter.phase("run")
                    reporter.host(notebook_id=notebook_id)
                    runtime = await host.start(notebook_id)
                    reporter.host(runtime_id=runtime.get("id"))
                    await host.run_cells(
                        notebook_id,
                        submitted=lambda run: reporter.host(
                            runtime_id=run.get("runtime_id"), run_id=run.get("id")
                        ),
                    )
                    return await selected.record(
                        host, notebook_id, destination, replace=replace, restore=False
                    )
                finally:
                    reporter.phase("cleanup")

    return await settled(own)
