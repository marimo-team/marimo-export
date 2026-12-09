"""Bind host capabilities beyond Host Protocol v1 through adapters.

This module is experimental. Its names, signatures, and the
`marimo_export.experimental.adapters` entry-point group can change in any
minor release, and the release notes list each change. The protocol client in
`marimo_export.host` follows Host Protocol v1.

An adapter binds a driver in each of four slots. `inputs` reads and sets input
controls, `overrides` rewrites cell source to override an input, `values` reads
a variable in a media type, and `resources` reads files that outputs reference.
`resolve_drivers` gives each slot to the highest-priority adapter that claims
it. `MarimoAdapter` binds marimo's native mechanisms on a marimo host at
priority 0.
"""

from marimo_export.host._adapters import (
    AdapterContext,
    ClosedDriver,
    DeniedDriver,
    HostAdapter,
    HostDrivers,
    InputDriver,
    InputSnapshot,
    OverridePlan,
    ReadFeature,
    ResourceReader,
    SourceOverrideDriver,
    UnsupportedDriver,
    ValueReader,
    check_reads,
    deny_operation,
    register_adapter,
    registered_adapters,
    require_driver,
    resolve_drivers,
    unregister_adapter,
)
from marimo_export.host._controls import Control, validate_widget_request
from marimo_export.host._marimo_adapter import (
    MarimoAdapter,
    MarimoResourceReader,
    PythonAstOverrideDriver,
)
from marimo_export.host._marimo_values import PythonScratchValueReader
from marimo_export.host._marimo_widgets import (
    MarimoWidgetChannel,
    MarimoWidgetDriver,
    WidgetChannel,
)

__all__ = [
    "AdapterContext",
    "ClosedDriver",
    "Control",
    "DeniedDriver",
    "HostAdapter",
    "HostDrivers",
    "InputDriver",
    "InputSnapshot",
    "MarimoAdapter",
    "MarimoResourceReader",
    "MarimoWidgetChannel",
    "MarimoWidgetDriver",
    "OverridePlan",
    "PythonAstOverrideDriver",
    "PythonScratchValueReader",
    "ReadFeature",
    "ResourceReader",
    "SourceOverrideDriver",
    "UnsupportedDriver",
    "ValueReader",
    "WidgetChannel",
    "check_reads",
    "deny_operation",
    "register_adapter",
    "registered_adapters",
    "require_driver",
    "resolve_drivers",
    "unregister_adapter",
    "validate_widget_request",
]
