"""Classify a failure into a process status and a diagnostic code."""

from __future__ import annotations

import asyncio
import signal
from dataclasses import dataclass

from marimo_export.errors import DeliveryError, ExportCancelled, SpecError
from marimo_export.host import HostError
from marimo_export.recording import RecordingError

# Codes this client raises or maps from HTTP statuses, and the host problem
# codes it reads. A host can name any problem type, so other codes collapse to
# `host_error` and never carry host-chosen text into a diagnostic. A failure
# spells a host code with underscores, as every other failure code.
_HOST_CODES = frozenset(
    {
        "busy",
        "closed",
        "conflict",
        "connection-failed",
        "forbidden",
        "host-error",
        "invalid-control",
        "invalid-file",
        "invalid-input",
        "invalid-request",
        "invalid-response",
        "no-host-record",
        "no-runtime",
        "nondeterministic",
        "not-acceptable",
        "not-found",
        "read-failed",
        "reset",
        "run-failed",
        "runtime-changed",
        "sensitive-input",
        "stale",
        "timeout",
        "too-large",
        "too-many-states",
        "unauthorized",
        "uncertain",
        "unavailable",
        "unreachable",
        "unsupported-operation",
        "unsupported-protocol",
        "value-rejected",
    }
)


# The code and message for each signal the CLI turns into cancellation.
_SIGNALS = {
    signal.SIGINT: ("interrupted", "Operation interrupted."),
    signal.SIGTERM: ("terminated", "Operation terminated."),
}


class Stopped(Exception):
    """A signal cancelled the command, and its restoration and cleanup finished.

    `cleanup` holds the diagnostics of cleanup steps that failed during the
    cancellation, such as an input that restoration left.
    """

    def __init__(self, signum: int, cleanup: tuple[str, ...] = ()) -> None:
        self.signum = signal.Signals(signum)
        self.code, message = _SIGNALS[self.signum]
        super().__init__(" ".join((message, *cleanup)))


@dataclass(frozen=True, slots=True)
class Failure:
    status: int
    code: str

    @property
    def cancelled(self) -> bool:
        """Whether the failure is a cancellation, as opposed to an error."""
        return self.status in (130, 143)


def classify(error: BaseException) -> Failure:
    """Return the CLI exit status and the diagnostic code for `error`."""
    leaves = getattr(error, "exceptions", None)
    if isinstance(leaves, tuple) and len(leaves) == 1 and isinstance(leaves[0], BaseException):
        return classify(leaves[0])
    if isinstance(error, Stopped):
        return Failure(128 + error.signum, error.code)
    if isinstance(error, (ExportCancelled, asyncio.CancelledError)):
        return Failure(130, "cancelled")
    if isinstance(error, KeyboardInterrupt):
        return Failure(130, "interrupted")
    if isinstance(error, RecordingError):
        return Failure(6, "recording_invalid")
    if isinstance(error, SpecError):
        return Failure(4, error.code)
    if isinstance(error, DeliveryError):
        return Failure(7, error.code)
    if isinstance(error, HostError):
        code = error.code if error.code in _HOST_CODES else "host-error"
        status = 5 if code in {"run-failed", "value-rejected"} else 3
        return Failure(status, code.replace("-", "_"))
    if isinstance(error, (OSError, TimeoutError)):
        return Failure(3, "environment_error")
    if isinstance(error, (TypeError, ValueError)):
        return Failure(2, "invalid_arguments")
    return Failure(1, "internal_error")
