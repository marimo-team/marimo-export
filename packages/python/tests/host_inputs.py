"""Drive a live notebook's controls through its resolved input driver."""

from __future__ import annotations

from collections.abc import Collection, Mapping

from marimo_export.host import HostClient
from marimo_export.host.experimental import InputDriver, require_driver, resolve_drivers
from marimo_export.wire import JsonValue


async def input_driver(host: HostClient, notebook: str) -> InputDriver:
    return require_driver((await resolve_drivers(host, notebook)).inputs, "drive controls")


async def shown_values(
    host: HostClient, notebook: str, names: Collection[str]
) -> dict[str, JsonValue]:
    inputs = await input_driver(host, notebook)
    return dict((await inputs.read_state(notebook, names=tuple(names))).values)


async def initial_values(
    host: HostClient, notebook: str, names: Collection[str]
) -> dict[str, JsonValue]:
    inputs = await input_driver(host, notebook)
    state = await inputs.read_state(notebook, names=tuple(names))
    return {name: control.initial for name, control in state.controls.items()}


async def set_controls(host: HostClient, notebook: str, values: Mapping[str, JsonValue]) -> None:
    inputs = await input_driver(host, notebook)
    await inputs.set_values(notebook, values, key=host.new_key())
