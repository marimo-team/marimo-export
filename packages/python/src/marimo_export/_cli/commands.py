from __future__ import annotations

import argparse
import base64
import hashlib
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from marimo_export._diagnostics import (
    carry_cleanup_failures,
    redact_credentials,
    safe_diagnostic,
)
from marimo_export._read import read
from marimo_export.host import (
    HostClient,
    HostError,
    HostRecord,
    LaunchOptions,
    MarimoLauncher,
    discover_hosts,
    open_host,
)
from marimo_export.host.experimental import require_driver, resolve_drivers
from marimo_export.recording import (
    MediaValue,
    ReadInfo,
    Recording,
    RecordingLimits,
    open_recording,
)
from marimo_export.standalone import (
    RecordingPlan,
    _notebook_file,
    _transform_reference,
    record_notebook,
)
from marimo_export.values import ReadSpec, Rules, Transform, is_text

_Source = TypeVar("_Source", Rules, Transform)


def _summary(recording: Recording) -> dict[str, object]:
    return {
        "path": str(recording.path),
        "states": len(recording.states),
        "default": recording.default_state,
    }


def _launch(arguments: argparse.Namespace) -> LaunchOptions:
    return LaunchOptions(
        startup_timeout=arguments.startup_timeout,
        timeout=arguments.timeout,
        launcher=MarimoLauncher(cache_cells=arguments.cache_cells),
        share_cache=arguments.share_cache,
    )


async def _inspect(arguments: argparse.Namespace) -> dict[str, Any]:
    launch = _launch(arguments)
    async with open_host(_notebook_file(arguments.notebook), **launch) as (host, (notebook,)):
        await host.start(notebook)
        await host.run_cells(notebook)
        snapshot = await host.snapshot(notebook, kinds=("cell", "document", "variable"))
        cells = []
        variables = []
        for event in snapshot:
            if event.kind == "cell":
                cell = event.data["cell"]
                cells.append({"id": cell["id"], "name": cell["name"]})
            elif event.kind == "variable":
                variable = event.data["variable"]
                variables.append({name: variable.get(name) for name in ("id", "name", "type")})
        drivers = await resolve_drivers(host, notebook)
        inputs = require_driver(drivers.inputs, "discover input controls")
        controls = (await inputs.read_state(notebook)).controls.values()
        return {
            "notebook_id": notebook,
            "cells": cells,
            "variables": variables,
            "controls": [
                {"name": c.name, "object_id": c.object_id, "domain": c.domain, "initial": c.initial}
                for c in controls
            ],
        }


def _answer(info: ReadInfo, media: MediaValue, output: str | None) -> dict[str, Any]:
    if output is not None:
        Path(output).write_bytes(media.bytes)
    text = media.bytes.decode("utf-8", "replace") if is_text(media.mimetype) else None
    return {
        "variable": info.variable,
        "variable_id": info.variable_id,
        "pointer": info.pointer,
        "transform": None
        if info.transform is None
        else {"language": info.transform.language, "sha256": info.transform.sha256},
        "accept": list(info.accept),
        "accepted": info.accepted,
        "revision": {"execution_id": info.revision.execution_id, "update": info.revision.update},
        "media": {
            "mimetype": media.mimetype,
            "size": media.size,
            "sha256": hashlib.sha256(media.bytes).hexdigest(),
            "width": media.width,
            "height": media.height,
        },
        "output": output,
        "text": text if output is None else None,
        "base64": base64.b64encode(media.bytes).decode("ascii")
        if output is None and text is None
        else None,
    }


def _source_file(load: Callable[[], _Source]) -> _Source:
    try:
        return load()
    except OSError as error:
        raise ValueError(f"Cannot read {error.filename}: {error.strerror}.") from None


async def _read(arguments: argparse.Namespace) -> dict[str, Any]:
    if (arguments.host is None) != (arguments.notebook_id is None):
        raise ValueError("--host and --notebook-id select a running notebook together.")
    if (arguments.notebook is None) == (arguments.host is None):
        raise ValueError("Read from a NOTEBOOK file or from --host and --notebook-id.")
    transform = arguments.transform
    spec = ReadSpec(
        arguments.variable,
        arguments.pointer,
        None
        if transform is None
        else _source_file(lambda: _transform_reference(transform, Path.cwd())),
        tuple(arguments.accept or ("application/json",)),
    )
    rules = tuple(_source_file(lambda path=path: Rules.from_file(path)) for path in arguments.rules)
    if arguments.host is None:
        notebook = _notebook_file(arguments.notebook)
        async with open_host(notebook, **_launch(arguments)) as (host, (book,)):
            await host.start(book)
            await host.run_cells(book)
            info, media = await read(host, book, spec, rules=rules)
        return _answer(info, media, arguments.output)
    client, secrets = _client(arguments.host, arguments.timeout)
    async with client as host:
        try:
            info, media = await read(host, arguments.notebook_id, spec, rules=rules)
        except HostError as error:
            raise _redacted(error, secrets) from error
    return _answer(info, media, arguments.output)


def _scrubbed(value: Any, secrets: tuple[str, ...]) -> Any:
    if isinstance(value, str):
        return redact_credentials(value, secrets=secrets)
    if isinstance(value, list):
        return [_scrubbed(item, secrets) for item in value]
    if isinstance(value, dict):
        return {_scrubbed(k, secrets): _scrubbed(v, secrets) for k, v in value.items()}
    return value


def _redacted(error: HostError, secrets: tuple[str, ...]) -> HostError:
    # A host problem can echo request credentials in any member, and the CLI
    # prints its members in JSON output.
    redacted = HostError(
        error.code,
        safe_diagnostic(error, secrets=secrets),
        status=error.status,
        problem=None if error.problem is None else _scrubbed(error.problem, secrets),
    )
    carry_cleanup_failures(error, redacted, secrets=secrets)
    return redacted


def _client(host: str, timeout: float) -> tuple[HostClient, tuple[str, ...]]:
    """Open a discovered host by its ID, or a host API URL with `MARIMO_EXPORT_HOST_TOKEN`.

    `MARIMO_EXPORT_ACCESS_TOKEN` opens marimo's editor, so it applies to a
    discovered host and to an API URL that ends in `/api/marimo/v1`.
    """
    site_token = os.environ.get("MARIMO_EXPORT_ACCESS_TOKEN")
    if host.startswith(("http://", "https://")):
        token = os.environ.get("MARIMO_EXPORT_HOST_TOKEN")
        if not token:
            raise ValueError("Set MARIMO_EXPORT_HOST_TOKEN to the bearer token of the host URL.")
        if not host.rstrip("/").endswith("/api/marimo/v1"):
            site_token = None
        client = HostClient(host, token, access_token=site_token, timeout=timeout)
        return client, (token, site_token or "")
    record = _discovered(host)
    client = HostClient.from_record(record, access_token=site_token, timeout=timeout)
    return client, (record.token, site_token or "")


def _discovered(host_id: str) -> HostRecord:
    host_record = next((item for item in discover_hosts() if item.id == host_id), None)
    if host_record is None:
        raise HostError("not-found", f"No live local host has ID {host_id!r}.")
    return host_record


async def _hosts(timeout: float) -> dict[str, Any]:
    hosts = []
    for item in discover_hosts():
        row: dict[str, Any] = {"id": item.id, "name": item.name, "url": item.url}
        try:
            async with HostClient.from_record(item, timeout=timeout) as host:
                events = await host.snapshot(kinds=("notebook",))
            row["notebooks"] = [
                {key: event.data["notebook"].get(key) for key in ("id", "name", "path")}
                for event in events
                if event.kind == "notebook"
            ]
        except HostError as error:
            row["error"] = {
                "code": error.code,
                "message": safe_diagnostic(error, secrets=(item.token,)),
            }
        hosts.append(row)
    return {"hosts": hosts}


async def run(args: argparse.Namespace) -> dict[str, Any]:
    if args.command == "verify":
        limits = RecordingLimits(
            manifest_bytes=args.manifest_bytes,
            member_bytes=args.member_bytes,
            total_bytes=args.total_bytes,
        )
        recording = open_recording(args.directory, limits=limits)
        recording.verify()
        return _summary(recording)
    if args.command == "hosts":
        return await _hosts(args.timeout)
    if args.command == "inspect":
        return await _inspect(args)
    if args.command == "read":
        return await _read(args)

    plan = RecordingPlan.from_file(args.plan) if args.plan is not None else RecordingPlan()
    if args.command == "record":
        recording = await record_notebook(
            args.notebook, args.output, plan=plan, replace=args.replace, **_launch(args)
        )
        return _summary(recording)
    client, secrets = _client(args.host, args.timeout)
    async with client as host:
        try:
            recording = await plan.record(host, args.notebook_id, args.output, replace=args.replace)
        except HostError as error:
            raise _redacted(error, secrets) from error
        return _summary(recording)
