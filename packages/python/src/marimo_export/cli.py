from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Sequence
from contextlib import suppress
from typing import Any

from marimo_export._cli.arguments import UsageError, parser
from marimo_export._cli.commands import run
from marimo_export._diagnostics import safe_diagnostic
from marimo_export.errors import DeliveryError, SpecError
from marimo_export.host import HostError
from marimo_export.recording import RecordingError


def _human(command: str, result: dict[str, Any]) -> str:
    if command == "hosts":
        lines = []
        for host in result["hosts"]:
            lines.append(f"{host['id']}  {host['name']}  {host['url']}")
            if "error" in host:
                lines.append(f"  {host['error']['message']}")
            for book in host.get("notebooks", ()):
                lines.append(f"  {book['id']}  {book['name']}")
        return "\n".join(lines) or "No local hosts found."
    if command == "inspect":
        lines = [f"Notebook {result['notebook_id']}"]
        for label in ("cells", "variables", "controls"):
            lines.append(label.capitalize())
            for row in result[label]:
                ident = row.get("id", row.get("object_id"))
                value = ""
                if label == "controls":
                    value = "  " + json.dumps(row["domain"], ensure_ascii=False)
                elif label == "variables" and row["type"] is not None:
                    value = f"  {row['type']}"
                lines.append(f"  {ident}  {row['name']}{value}")
        return "\n".join(lines)
    verb = "Verified" if command == "verify" else "Recorded"
    noun = "state" if result["states"] == 1 else "states"
    return f"{verb} {result['states']} {noun} at {result['path']} (default {result['default']})."


def _secrets(argv: Sequence[str]) -> tuple[str, ...]:
    values = [os.environ.get("MARIMO_EXPORT_ACCESS_TOKEN", "")]
    for index, arg in enumerate(argv):
        key, equals, inline = arg.partition("=")
        if key in ("--access-token", "--host-token", "--server-token", "--token"):
            if equals:
                values.append(inline)
            elif index + 1 < len(argv):
                values.append(argv[index + 1])
    return tuple(v for v in values if v)


def _failure(error: Exception) -> tuple[int, str]:
    if isinstance(error, RecordingError):
        return 6, "recording_invalid"
    if isinstance(error, SpecError):
        return 4, error.code
    if isinstance(error, DeliveryError):
        return 7, error.code
    if isinstance(error, HostError):
        return 5 if error.code in {"run-failed", "value-rejected"} else 3, error.code
    if isinstance(error, (OSError, TimeoutError)):
        return 3, "environment_error"
    if isinstance(error, (TypeError, ValueError)):
        return 2, "invalid_arguments"
    return 1, "internal_error"


def main(argv: Sequence[str] | None = None) -> int:
    """Run the recording CLI and return its process exit status."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        try:
            args = parser().parse_args(arguments)
            result = asyncio.run(run(args))
        except KeyboardInterrupt:
            status, code, message = 130, "interrupted", "Operation interrupted."
        except Exception as error:
            status, code = _failure(error)
            message = (
                "Internal recording failure."
                if status == 1
                else safe_diagnostic(error, secrets=_secrets(arguments))
            )
            if isinstance(error, UsageError) and "--json" not in arguments:
                sys.stderr.write(error.usage)
        else:
            if args.json:
                print(
                    json.dumps({"ok": True, "result": result}, ensure_ascii=True, allow_nan=False)
                )
            else:
                print(_human(args.command, result))
            return 0
        if "--json" in arguments:
            print(json.dumps({"ok": False, "error": {"code": code, "message": message}}))
        else:
            print(f"error: {message}", file=sys.stderr)
        return status
    except BrokenPipeError:
        with suppress(OSError):
            sys.stdout.close()
        return 141
