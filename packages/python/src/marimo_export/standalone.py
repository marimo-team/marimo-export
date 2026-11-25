"""Record a notebook file using a declarative recording plan."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal

import msgspec

from marimo_export._config_file import load_config
from marimo_export.delivery import preflight_recording_destination
from marimo_export.errors import SpecError
from marimo_export.host import HostClient, open_host
from marimo_export.recorder import ReadSpec, record
from marimo_export.recording import Recording, RecordingLimits
from marimo_export.spec import StateSpace
from marimo_export.values import Size
from marimo_export.wire import portable_json


class _Read(msgspec.Struct, forbid_unknown_fields=True):
    variable: str
    pointer: str = ""
    accept: tuple[str, ...] = ()
    size: dict[str, float] | None = None


class _PlanFile(msgspec.Struct, forbid_unknown_fields=True):
    default_state: str | None = None
    states: dict[str, dict[str, Any]] = msgspec.field(default_factory=dict)
    matrix: dict[str, list[Any]] = msgspec.field(default_factory=dict)
    reads: dict[str, _Read] = msgspec.field(default_factory=dict)
    outputs: Literal["all"] | tuple[str, ...] = "all"
    ordinary: tuple[str, ...] = ()
    widgets: bool | None = None
    include_code: bool = False
    limits: dict[str, int] = msgspec.field(default_factory=dict)


@dataclass(frozen=True, slots=True, kw_only=True)
class RecordingPlan:
    """State space, named reads, output selection and budgets for a recording."""

    states: StateSpace | None = None
    reads: Mapping[str, ReadSpec] = field(default_factory=dict)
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
        """Load a strict JSON or YAML recording plan."""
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
                        read.accept,
                        Size(**read.size) if read.size is not None else None,
                    )
                    for name, read in parsed.reads.items()
                },
                outputs=parsed.outputs,
                ordinary=parsed.ordinary,
                widgets=parsed.widgets,
                include_code=parsed.include_code,
                limits=RecordingLimits(**parsed.limits),
            )
        except (TypeError, ValueError) as error:
            raise SpecError(f"Invalid recording plan {path}: {error}") from error

    async def record(
        self,
        host: HostClient,
        notebook_id: str,
        destination: str | os.PathLike[str],
        *,
        replace: bool = False,
    ) -> Recording:
        """Apply this plan to an initialized host notebook."""
        return await record(
            host,
            notebook_id,
            destination,
            states=self.states,
            reads=self.reads,
            outputs=self.outputs,
            ordinary=self.ordinary,
            widgets=self.widgets,
            include_code=self.include_code,
            limits=self.limits,
            replace=replace,
        )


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
    command: Sequence[str] = ("marimo",),
    startup_timeout: float = 60.0,
    timeout: float = 60.0,
    cache_cells: bool | None = None,
    replace: bool = False,
) -> Recording:
    """Run a private copy of a notebook, record it, and close the owned host."""
    if plan is not None and not isinstance(plan, RecordingPlan):
        raise TypeError("plan must be a RecordingPlan.")
    selected = RecordingPlan() if plan is None else plan
    source = _notebook_file(notebook)
    preflight_recording_destination(destination, replace=replace, sources=(source,))
    async with open_host(
        source,
        command=command,
        startup_timeout=startup_timeout,
        timeout=timeout,
        cache_cells=cache_cells,
    ) as (host, (notebook_id,)):
        await host.start(notebook_id)
        await host.run_cells(notebook_id)
        return await selected.record(host, notebook_id, destination, replace=replace)
