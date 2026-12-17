from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from typing import Any

from marimo_export._cli.arguments import UsageError, parser
from marimo_export._cli.commands import run
from marimo_export._cli.observe import Lines, Signals, observed, stopping
from marimo_export._diagnostics import safe_diagnostic
from marimo_export._failures import Stopped, classify
from marimo_export.operation import ExportOperation

_PREVIEW_LINES = 20
_PREVIEW_CHARS = 2_000


def _bytes(size: int) -> str:
    amount = float(size)
    for unit in ("B", "KiB", "MiB"):
        if amount < 1024 or unit == "MiB":
            return f"{size} B" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    raise AssertionError


def _labeled(rows: list[tuple[str, str]]) -> list[str]:
    width = max(len(label) for label, _ in rows)
    return [f"{label.ljust(width)}  {value}" for label, value in rows]


def _read_view(result: dict[str, Any]) -> str:
    media, revision = result["media"], result["revision"]
    rows = [("Variable", result["variable"])]
    if result["pointer"]:
        rows.append(("Pointer", result["pointer"]))
    rows.append(("Revision", f"{revision['execution_id']} update {revision['update']}"))
    rows.append(("Media", f"{media['mimetype']}, {_bytes(media['size'])}"))
    if media["width"] is not None and media["height"] is not None:
        rows.append(("Display", f"{media['width']} x {media['height']} px"))
    if result["output"] is not None:
        rows.append(("Written", result["output"]))
    lines = _labeled(rows)
    text = result["text"]
    if text is not None:
        preview = "\n".join(text[:_PREVIEW_CHARS].splitlines()[:_PREVIEW_LINES])
        lines += ["", preview] if preview else []
        if len(preview) < len(text):
            lines.append(f"... {_bytes(media['size'] - len(preview.encode()))} more, use -o FILE")
    elif result["output"] is None:
        lines += ["", "Binary media. Use -o FILE to save it."]
    return "\n".join(lines)


def _problem_view(problem: dict[str, Any]) -> str:
    rows = [
        (label, str(problem[key]))
        for label, key in (("Path", "path"), ("Type", "value_type"), ("Fix", "fix"))
        if problem.get(key) not in (None, "")
    ]
    if problem.get("available"):
        rows.append(("Available", ", ".join(problem["available"])))
    return "\n".join(f"  {line}" for line in _labeled(rows)) if rows else ""


_STATUSES = {
    "forbidden": 403,
    "invalid_arguments": 400,
    "invalid_request": 400,
    "not_acceptable": 406,
    "not_found": 404,
    "conflict": 409,
    "nondeterministic": 409,
    "too_large": 413,
    "unauthorized": 401,
    "unavailable": 503,
    "unsupported_operation": 501,
}
_PROBLEM_FIELDS = ("path", "value_type", "accept", "available", "fix")


def _problem(error: BaseException, code: str, message: str) -> dict[str, Any]:
    """Describe a failure as a problem, with the host's structured fields when it gave them."""
    found = getattr(error, "problem", None)
    host = found if isinstance(found, dict) else {}
    status = host.get("status", getattr(error, "status", None))
    problem: dict[str, Any] = {
        "type": host.get("type", f"urn:marimo-export:problem:{code}"),
        "title": host.get("title", code.replace("_", " ").capitalize()),
        "status": status if type(status) is int else _STATUSES.get(code, 500),
        "detail": message,
    }
    problem.update((key, host[key]) for key in _PROBLEM_FIELDS if key in host)
    return problem


def _human(command: str, result: dict[str, Any]) -> str:
    if command == "read":
        return _read_view(result)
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
    values = [
        os.environ.get("MARIMO_EXPORT_ACCESS_TOKEN", ""),
        os.environ.get("MARIMO_EXPORT_HOST_TOKEN", ""),
    ]
    for index, arg in enumerate(argv):
        key, equals, inline = arg.partition("=")
        if key in ("--access-token", "--host-token", "--server-token", "--token"):
            if equals:
                values.append(inline)
            elif index + 1 < len(argv):
                values.append(argv[index + 1])
    return tuple(v for v in values if v)


def _event(wire: dict[str, Any]) -> str:
    return json.dumps(wire, ensure_ascii=True, allow_nan=False) + "\n"


def _progress(wire: dict[str, Any]) -> str:
    text = str(wire["phase"] if wire["outcome"] == "running" else wire["outcome"])
    if wire["total"]:
        text += f" {wire['completed']}/{wire['total']}"
    return _CLEAR_LINE + text


_CLEAR_LINE = "\r\x1b[K"


def _execute(
    work: Callable[[], Awaitable[Any]],
    operation: ExportOperation | None,
    output: Lines | None,
    mode: str,
) -> Any:
    signals = Signals(operation)

    async def stoppable() -> Any:
        return await signals.run(work)

    async def main() -> Any:
        with signals.installed():
            if operation is None or output is None:
                return await stoppable()
            render = _event if mode == "events" else _progress
            return await observed(operation, stoppable, lambda wire: output.put(render(wire)))

    return asyncio.run(main())


def _silence_stdout() -> None:
    # The interpreter flushes stdout again at exit. Point it at the null
    # device so a closed pipe does not print a second error.
    with suppress(OSError, ValueError):
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, sys.stdout.fileno())
        os.close(null)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the recording CLI and return its process exit status."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    mode = "json" if "--json" in arguments else "events" if "--events" in arguments else "human"
    args = None
    operation: ExportOperation | None = None
    output: Lines | None = None
    result: Any = None
    status, code, message = 0, "", ""
    problem: dict[str, Any] | None = None
    try:
        try:
            with stopping():
                try:
                    args = parser().parse_args(arguments)
                except (UsageError, Stopped) as rejected:
                    if mode != "events":
                        raise
                    # The event stream still ends with a terminal update.
                    rejection = rejected

                    async def work() -> Any:
                        raise rejection
                else:

                    async def work() -> Any:
                        return await run(args)

                if mode == "events" or (
                    mode == "human"
                    and args is not None
                    and args.command in ("record", "capture")
                    and sys.stderr.isatty()
                ):
                    operation = ExportOperation()
                    output = Lines(sys.stdout if mode == "events" else sys.stderr)
                result = _execute(work, operation, output, mode)
        except KeyboardInterrupt as error:
            status, code, message = 130, "interrupted", "Operation interrupted."
            problem = _problem(error, code, message)
        except Exception as error:
            failure = classify(error)
            status, code = failure.status, failure.code
            message = (
                "Internal recording failure."
                if status == 1
                else safe_diagnostic(error, secrets=_secrets(arguments))
            )
            if isinstance(error, UsageError) and mode != "json":
                sys.stderr.write(error.usage)
            problem = _problem(error, code, message)
        if mode == "events" and operation is not None and output is not None:
            ending = {"result": result} if status == 0 else {"error": {"code": code}}
            output.put(_event({**operation.snapshot.wire(), **ending}))
            output.close()
            if output.broken:
                _silence_stdout()
                return 141
            return status
        if output is not None:
            output.put(_CLEAR_LINE)
            output.close()
        if status == 0:
            assert args is not None
            if mode == "json":
                print(
                    json.dumps({"ok": True, "result": result}, ensure_ascii=True, allow_nan=False)
                )
            else:
                print(_human(args.command, result))
            return 0
        reported: dict[str, Any] = {"code": code, "message": message, "problem": problem}
        if mode == "json":
            print(json.dumps({"ok": False, "error": reported}))
        else:
            print(f"error: {message}", file=sys.stderr)
            view = "" if problem is None else _problem_view(problem)
            if view:
                print(view, file=sys.stderr)
        return status
    except BrokenPipeError:
        _silence_stdout()
        return 141
