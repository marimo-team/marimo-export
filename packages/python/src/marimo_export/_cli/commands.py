from __future__ import annotations

import argparse
import os
from typing import Any

from marimo_export._diagnostics import carry_cleanup_failures, safe_diagnostic
from marimo_export.host import (
    HostClient,
    HostError,
    HostRecord,
    LaunchOptions,
    discover_hosts,
    open_host,
    require_driver,
    resolve_drivers,
)
from marimo_export.host.marimo import MarimoLauncher
from marimo_export.recording import (
    Recording,
    RecordingLimits,
    open_recording,
)
from marimo_export.standalone import (
    RecordingPlan,
    _notebook_file,
    record_notebook,
)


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


def _redacted(error: HostError, secrets: tuple[str, ...]) -> HostError:
    redacted = HostError(
        error.code,
        safe_diagnostic(error, secrets=secrets),
        status=error.status,
        problem=error.problem,
    )
    carry_cleanup_failures(error, redacted, secrets=secrets)
    return redacted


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

    plan = RecordingPlan.from_file(args.plan) if args.plan is not None else RecordingPlan()
    if args.command == "record":
        recording = await record_notebook(
            args.notebook, args.output, plan=plan, replace=args.replace, **_launch(args)
        )
        return _summary(recording)
    host_record = _discovered(args.host_id)
    site_token = os.environ.get("MARIMO_EXPORT_ACCESS_TOKEN")
    async with HostClient.from_record(
        host_record, access_token=site_token, timeout=args.timeout
    ) as host:
        try:
            recording = await plan.record(host, args.notebook_id, args.output, replace=args.replace)
        except HostError as error:
            raise _redacted(error, (host_record.token, site_token or "")) from error
        return _summary(recording)
