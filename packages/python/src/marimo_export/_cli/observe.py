from __future__ import annotations

import asyncio
import signal
import threading
from collections import deque
from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager, suppress
from typing import IO, Any, TypeVar

import anyio

from marimo_export._diagnostics import cleanup_failures
from marimo_export._failures import Stopped, classify
from marimo_export.operation import ExportOperation

T = TypeVar("T")
_TERMINAL = frozenset({"succeeded", "failed", "cancelled"})


class Lines:
    """Write text from a worker thread so a slow reader never blocks the event loop.

    The queue keeps the newest `limit` entries. Each update carries the full
    operation state, so dropping an older one loses no current information.
    """

    def __init__(self, stream: IO[str], limit: int = 256) -> None:
        self.broken = False
        self._stream = stream
        self._pending: deque[str] = deque(maxlen=limit)
        self._ready = threading.Condition()
        self._closed = False
        self._thread: threading.Thread | None = None

    def put(self, text: str) -> None:
        with self._ready:
            if self._thread is None:
                # The opening snapshot must reach the reader even if later updates overflow.
                self._thread = threading.Thread(
                    target=self._drain, args=(text,), name="marimo-export-output", daemon=True
                )
                self._thread.start()
            elif not self.broken:
                self._pending.append(text)
                self._ready.notify()

    def close(self) -> None:
        """Wait until the reader has taken every queued entry or closed the pipe."""
        with self._ready:
            self._closed = True
            self._ready.notify()
        if self._thread is not None:
            self._thread.join()

    def _drain(self, text: str) -> None:
        while True:
            try:
                self._stream.write(text)
                self._stream.flush()
            except (OSError, ValueError):
                with self._ready:
                    self.broken = True
                    self._pending.clear()
                return
            with self._ready:
                while not self._pending and not self._closed:
                    self._ready.wait()
                if not self._pending:
                    return
                text = self._pending.popleft()


@contextmanager
def stopping() -> Generator[None, None, None]:
    """Raise `Stopped` for SIGINT and SIGTERM outside the event loop, as during parsing."""

    def stop(signum: int, frame: object) -> None:
        raise Stopped(signum)

    previous = {}
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, stop)
    try:
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


class Signals:
    """Turn SIGINT and SIGTERM into cancellation of the command's work.

    The first signal cancels the scope around the work through AnyIO, so
    shielded restoration and cleanup finish first. Later signals change
    nothing. The work then raises `Stopped` for the first signal, also when
    it failed with another error after the signal arrived.
    """

    def __init__(self, operation: ExportOperation | None) -> None:
        self._operation = operation
        self.received: int | None = None
        self._scope: anyio.CancelScope | None = None

    def deliver(self, signum: int) -> None:
        if self.received is None:
            self.received = signum
            if self._operation is not None:
                self._operation._acknowledge_cancel()
        if self._scope is not None:
            self._scope.cancel()

    @contextmanager
    def installed(self) -> Generator[None, None, None]:
        """Handle the signals on the running event loop while the context is open."""
        loop = asyncio.get_running_loop()

        def enqueue(signum, frame) -> None:
            loop.call_soon_threadsafe(self.deliver, signum)

        installed = {}
        try:
            for signum in (signal.SIGINT, signal.SIGTERM):
                previous = signal.getsignal(signum)
                if previous is not None:
                    with suppress(ValueError):
                        signal.signal(signum, enqueue)
                        installed[signum] = previous
            yield
        finally:
            for signum, previous in installed.items():
                signal.signal(signum, previous)

    async def run(self, work: Callable[[], Awaitable[T]]) -> T:
        """Await `work()`, raising `Stopped` when a signal cancelled it."""
        cleanup: tuple[str, ...] = ()
        with anyio.CancelScope() as scope:
            self._scope = scope
            if self.received is not None:
                scope.cancel()
            try:
                result = await work()
            except anyio.get_cancelled_exc_class() as cancelled:
                cleanup = cleanup_failures(cancelled)
                raise
            except Exception as error:
                if self.received is None:
                    raise
                # The work failed before the cancellation reached it. The
                # signal still decides the outcome, and the failure joins
                # the message.
                known = classify(error).status != 1
                text = str(error) if known else "Internal recording failure."
                raise Stopped(self.received, (text, *cleanup_failures(error))) from error
            finally:
                self._scope = None
        if scope.cancelled_caught:
            assert self.received is not None
            raise Stopped(self.received, cleanup)
        return result


async def observed(
    operation: ExportOperation,
    work: Callable[[], Awaitable[T]],
    emit: Callable[[dict[str, Any]], None],
) -> T:
    """Run `work` under `operation` and emit each pending or running update.

    The terminal update is left to the caller, which adds the command result
    or error to `operation.snapshot`.
    """
    async with operation.subscribe() as updates:
        emit((await anext(updates)).wire())

        async def forward() -> None:
            async for update in updates:
                wire = update.wire()
                if wire["outcome"] in _TERMINAL:
                    return
                emit(wire)

        forwarding = asyncio.create_task(forward())
        try:
            return await operation.run(work)
        finally:
            await forwarding
