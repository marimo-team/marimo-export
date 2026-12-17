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
    read = commands.add_parser(
        "read",
        help="read one notebook value in a media type",
        epilog="Set MARIMO_EXPORT_HOST_TOKEN for a host API URL, and MARIMO_EXPORT_ACCESS_TOKEN "
        "for a running host that requires editor access.",
    )
    read.add_argument(
        "notebook",
        metavar="NOTEBOOK",
        nargs="?",
        help="notebook file to run, or omit it with --host and --notebook-id",
    )
    read.add_argument("variable", metavar="VARIABLE", help="notebook variable to read")
    read.add_argument("--pointer", default="", metavar="P", help="JSON Pointer into the value")
    read.add_argument(
        "--transform",
        metavar="FILE:FN|EXPR",
        help="function in a Python file, or a Python expression that evaluates to a callable",
    )
    read.add_argument(
        "--rules",
        action="extend",
        nargs="+",
        default=[],
        metavar="FILE",
        help="Python rules modules. A later file wins for the same type",
    )
    read.add_argument(
        "--accept",
        action="extend",
        nargs="+",
        metavar="TYPE",
        help="media types in preference order (default: application/json)",
    )
    read.add_argument(
        "--host",
        metavar="HOST",
        help="read from a running host: an ID reported by hosts, or a host API URL",
    )
    read.add_argument("--notebook-id", metavar="ID", help="notebook ID on the running host")
    read.add_argument("-o", "--output", metavar="FILE", help="write the media bytes to FILE")
    hosts = commands.add_parser("hosts", help="list local hosts and their notebook IDs")
    capture = commands.add_parser(
        "capture",
        help="record an initialized notebook on a running host",
        epilog="Set MARIMO_EXPORT_HOST_TOKEN for a host API URL, and MARIMO_EXPORT_ACCESS_TOKEN "
        "for reads and writes that require editor access.",
    )
    capture.add_argument(
        "host", metavar="HOST", help="host ID reported by hosts, or a host API URL"
    )
    capture.add_argument(
        "notebook_id", metavar="NOTEBOOK_ID", help="notebook ID in the host catalog"
    )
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
    for command in (record, inspect, read):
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
    for command in (record, inspect, read, hosts, capture):
        command.add_argument(
            "--timeout",
            metavar="SECONDS",
            type=_timeout,
            default=60.0,
            help="seconds for each host request, including retries while the host is "
            "unavailable (default: 60)",
        )
    for command in (inspect, read, hosts, verify):
        command.add_argument("--json", action="store_true", help="write one JSON result or error")
    for command in (record, capture):
        output = command.add_mutually_exclusive_group()
        output.add_argument("--json", action="store_true", help="write one JSON result or error")
        output.add_argument(
            "--events",
            action="store_true",
            help="write one JSON progress update per line, ending with the result or error",
        )
    return result
