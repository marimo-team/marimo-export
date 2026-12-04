"""Connect to Host Protocol v1 servers, run notebooks, and bind capability drivers.

`HostClient` speaks the core protocol. Adapters bind the drivers that read and
set inputs, override ordinary inputs, read values, and read referenced files,
as `marimo_export.host.adapters` describes. `marimo_export.host.marimo`
holds the built-in adapter for marimo's native mechanisms.
"""

from marimo_export.host._client import (
    HostCapabilities,
    HostClient,
    HostError,
    HostEvent,
    ProjectCopy,
    connect_host,
    file_length,
)
from marimo_export.host._controls import Control, WidgetState, validate_widget_request
from marimo_export.host._copy import CopyLimitError, measure_copy
from marimo_export.host._discovery import HostRecord, discover_hosts, hosts_directory
from marimo_export.host._managed import LaunchOptions, open_host
from marimo_export.host._values import MediaHandle, Revision, ValueMedia, ValueRead
from marimo_export.host.adapters import (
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
from marimo_export.host.launchers import HostLauncher, LaunchCommand, SubprocessLauncher
from marimo_export.host.program import build_read_code, read_program_source

__all__ = [
    "AdapterContext",
    "ClosedDriver",
    "Control",
    "CopyLimitError",
    "DeniedDriver",
    "HostAdapter",
    "HostCapabilities",
    "HostClient",
    "HostDrivers",
    "HostError",
    "HostEvent",
    "HostLauncher",
    "HostRecord",
    "InputDriver",
    "InputSnapshot",
    "LaunchCommand",
    "LaunchOptions",
    "MediaHandle",
    "OverridePlan",
    "ProjectCopy",
    "ReadFeature",
    "ResourceReader",
    "Revision",
    "SourceOverrideDriver",
    "SubprocessLauncher",
    "UnsupportedDriver",
    "ValueMedia",
    "ValueRead",
    "ValueReader",
    "WidgetState",
    "build_read_code",
    "check_reads",
    "connect_host",
    "deny_operation",
    "discover_hosts",
    "file_length",
    "hosts_directory",
    "measure_copy",
    "open_host",
    "read_program_source",
    "register_adapter",
    "registered_adapters",
    "require_driver",
    "resolve_drivers",
    "unregister_adapter",
    "validate_widget_request",
]
