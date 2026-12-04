from __future__ import annotations

import argparse
import math
from importlib.metadata import version

from marimo_export.recording import RecordingLimits


class UsageError(ValueError):
    def __init__(self, message: str, usage: str) -> None:
        super().__init__(message)
        self.usage = usage


class ArgumentParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, allow_abbrev=False, **kwargs)

    def error(self, message: str):
        raise UsageError(message, self.format_usage())


def _timeout(value: str) -> float:
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("timeout must be positive and finite")
    return seconds


def parser() -> ArgumentParser:
    result = ArgumentParser(prog="marimo-export", description="Record and verify notebook states.")
    result.add_argument(
        "--version", action="version", version=f"%(prog)s {version('marimo-export')}"
    )
    commands = result.add_subparsers(dest="command", required=True)
    record = commands.add_parser("record", help="run a private notebook copy and write a recording")
    record.add_argument("notebook", metavar="NOTEBOOK", help="notebook file to execute")
    inspect = commands.add_parser(
        "inspect", help="run a notebook and list its cells, variables and controls"
    )
    inspect.add_argument("notebook", metavar="NOTEBOOK", help="notebook file to inspect")
    hosts = commands.add_parser("hosts", help="list local hosts and their notebook IDs")
    capture = commands.add_parser(
        "capture",
        help="record an initialized notebook on a discovered host",
        epilog="Set MARIMO_EXPORT_ACCESS_TOKEN for reads and writes that require editor access.",
    )
    capture.add_argument("host_id", metavar="HOST_ID", help="host ID reported by hosts")
    capture.add_argument("notebook_id", metavar="NOTEBOOK_ID", help="notebook ID reported by hosts")
    verify = commands.add_parser("verify", help="check every state and referenced media file")
    verify.add_argument("directory", metavar="DIR", help="directory containing recording.json")
    limits = RecordingLimits()
    for field in ("manifest_bytes", "member_bytes", "total_bytes"):
        verify.add_argument(
            "--" + field.replace("_", "-"),
            metavar="N",
            type=int,
            default=getattr(limits, field),
            help=f"{field.replace('_', ' ')} budget",
        )
    for command in (record, capture):
        command.add_argument(
            "--output", required=True, metavar="DIR", help="recording directory to publish"
        )
        command.add_argument("--plan", metavar="FILE", help="JSON or YAML recording plan")
        command.add_argument(
            "--replace", action="store_true", help="replace an existing recording directory"
        )
    for command in (record, inspect):
        command.add_argument(
            "--startup-timeout",
            metavar="SECONDS",
            type=_timeout,
            default=60.0,
            help="seconds to wait for the launched host to become ready (default: 60)",
        )
        command.add_argument(
            "--cache-cells",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="override the owned host's automatic cell cache setting",
        )
        command.add_argument(
            "--share-cache",
            action=argparse.BooleanOptionalAction,
            default=True,
            help="link the private copy's computation cache to the notebook folder's cache "
            "(default: on)",
        )
    for command in (record, inspect, hosts, capture):
        command.add_argument(
            "--timeout",
            metavar="SECONDS",
            type=_timeout,
            default=60.0,
            help="host request timeout in seconds (default: 60)",
        )
    for command in (record, inspect, hosts, capture, verify):
        command.add_argument("--json", action="store_true", help="write one JSON result or error")
    return result
