"""Observe one export through immutable, sequenced snapshots."""

from __future__ import annotations

import asyncio
import dataclasses
import math
import uuid
from collections import deque
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Generator
from contextlib import asynccontextmanager, contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

import anyio

from marimo_export._diagnostics import carry_cleanup_failures
from marimo_export._failures import classify
from marimo_export.errors import ExportCancelled

T = TypeVar("T")

Outcome = Literal["pending", "running", "succeeded", "failed", "cancelled"]
Phase = Literal[
    "idle", "start", "launch", "run", "baseline", "capture", "restore", "verify", "publish",
    "cleanup",
]  # fmt: skip
Kind = Literal[
    "created", "started", "phase", "state", "host", "read", "progress", "restoration",
    "publication", "cancel", "finished",
]  # fmt: skip
Publication = Literal["pending", "committed", "committed_with_warnings", "unchanged"]
Restoration = Literal["pending", "not_needed", "restored", "skipped", "conflict", "failed"]
Consequence = Literal["recorded", "omitted", "fatal"]

# An export enters its phases in this order and skips the ones it does not need.
_PHASES: tuple[Phase, ...] = (
    "idle", "start", "launch", "run", "baseline", "capture", "restore", "verify", "publish",
    "cleanup",
)  # fmt: skip
_TERMINAL = frozenset({"succeeded", "failed", "cancelled"})
# Snapshots keep the earliest read failures, so a long plan cannot grow every
# later snapshot. `read_failure_count` still counts each one.
_READ_FAILURES = 32
# The fields each progress transition may change.
_CHANGES: dict[str, frozenset[str]] = {
    "phase": frozenset({"phase"}),
    "state": frozenset({"state"}),
    "host": frozenset({"host"}),
    "read": frozenset({"failure"}),
    "progress": frozenset({"total", "completed", "state"}),
    "restoration": frozenset({"restoration"}),
    "publication": frozenset({"publication"}),
}


@dataclass(frozen=True, slots=True)
class HostIds:
    """Host records this export addressed, as the host named them in its answers.

    `run_id` is the run the export most recently submitted for a state or for
    the owned host's first run. Restoration runs leave it unchanged.
    """

    notebook_id: str | None = None
    runtime_id: str | None = None
    run_id: str | None = None


@dataclass(frozen=True, slots=True)
class ReadFailure:
    """A named read that failed in one state, and what the recorder did about it.

    `recorded` keeps the host's problem in the state, `omitted` leaves a read of
    an unbound variable out of the state, and `fatal` stopped the export.
    """

    state: str | None
    read: str
    code: str
    consequence: Consequence


@dataclass(frozen=True, slots=True)
class ExportSnapshot:
    """The complete state of an export operation after one transition.

    `sequence` is 0 before `run()` and grows by one with each transition, so a
    subscriber that skipped updates sees the gap and still holds the full state.
    """

    export_id: str
    sequence: int
    kind: Kind
    phase: Phase
    outcome: Outcome
    publication: Publication
    restoration: Restoration
    completed: int
    total: int | None
    code: str | None
    state: str | None = None
    host: HostIds = HostIds()
    read_failures: tuple[ReadFailure, ...] = ()
    read_failure_count: int = 0
    cancel_requested: bool = False

    @property
    def terminal(self) -> bool:
        return self.outcome in _TERMINAL

    def wire(self) -> dict[str, object]:
        """Return the version 1 JSON object for this snapshot."""
        wire = dataclasses.asdict(self)
        wire["read_failures"] = list(wire["read_failures"])
        return {"version": 1, **wire}


def advance(snapshot: ExportSnapshot, kind: Kind, **changes: Any) -> ExportSnapshot:
    """Return the snapshot after one transition, or raise ValueError for an illegal one."""
    if snapshot.terminal:
        raise ValueError("A finished export takes no transitions.")
    if kind == "cancel":
        _require(not snapshot.cancel_requested, "Cancellation is requested once.")
        changes = {"cancel_requested": True}
    elif kind == "started":
        _require(snapshot.outcome == "pending", "An export starts once.")
        changes = {"outcome": "running", "phase": "start"}
    elif kind == "finished":
        outcome = changes["outcome"]
        _require(outcome in _TERMINAL, "An export finishes with a terminal outcome.")
        _require((changes.get("code") is None) == (outcome == "succeeded"), "Failures name a code.")
        if snapshot.publication == "pending":
            changes["publication"] = "unchanged"
        if snapshot.restoration == "pending":
            changes["restoration"] = "not_needed"
    else:
        _require(snapshot.outcome == "running", "Only a running export reports progress.")
        _require(kind in _CHANGES and changes.keys() <= _CHANGES[kind], "Unknown change.")
        if kind == "phase":
            phase = changes["phase"]
            _require(phase in _PHASES, "Unknown phase.")
            _require(
                _PHASES.index(phase) > _PHASES.index(snapshot.phase), "Phases only move forward."
            )
        elif kind == "state":
            _require(snapshot.phase == "capture", "States start during capture.")
            _require(isinstance(changes["state"], str), "A state has an alias.")
        elif kind == "host":
            _require(isinstance(changes["host"], HostIds), "Host IDs are HostIds.")
        elif kind == "read":
            failure = changes.pop("failure")
            if not isinstance(failure, ReadFailure):
                raise ValueError("A read reports a ReadFailure.")
            _require(failure.state == snapshot.state, "A read failure names the current state.")
            if len(snapshot.read_failures) < _READ_FAILURES:
                changes["read_failures"] = (*snapshot.read_failures, failure)
            changes["read_failure_count"] = snapshot.read_failure_count + 1
        elif kind == "progress":
            total, completed = changes.get("total", snapshot.total), changes["completed"]
            _require(snapshot.total is None or total == snapshot.total, "The total is fixed.")
            _require(
                isinstance(total, int)
                and isinstance(completed, int)
                and 0 <= snapshot.completed <= completed <= total,
                "Completed states only grow up to the total.",
            )
        elif kind == "restoration":
            _require(snapshot.restoration == "pending", "Restoration settles once.")
            _require(changes["restoration"] != "pending", "Restoration settles to a result.")
        elif kind == "publication":
            _require(snapshot.publication == "pending", "Publication commits once.")
            _require(
                changes["publication"] in ("committed", "committed_with_warnings"),
                "Publication reports a commit.",
            )
    return dataclasses.replace(snapshot, sequence=snapshot.sequence + 1, kind=kind, **changes)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


class _Subscription:
    """Snapshots one subscriber has not taken yet, at most `limit` of them.

    A full buffer is replaced by the newest snapshot, so a slow subscriber
    skips to the current state and the terminal snapshot always arrives.
    """

    def __init__(self, current: ExportSnapshot, limit: int) -> None:
        self._buffer = deque([current])
        self._limit = limit
        self._wake = anyio.Event()
        self._done = False

    def offer(self, snapshot: ExportSnapshot) -> None:
        if len(self._buffer) >= self._limit:
            self._buffer.clear()
        self._buffer.append(snapshot)
        self._wake.set()

    def close(self) -> None:
        self._done = True
        self._buffer.clear()
        self._wake.set()

    def __aiter__(self) -> _Subscription:
        return self

    async def __anext__(self) -> ExportSnapshot:
        while not self._buffer:
            if self._done:
                raise StopAsyncIteration
            await self._wake.wait()
            self._wake = anyio.Event()
        snapshot = self._buffer.popleft()
        if snapshot.terminal:
            self._done = True
        return snapshot


class ExportOperation:
    """Run one export and publish each of its transitions to subscribers.

    `run()` awaits a zero-argument coroutine function once. The first
    `record()`, `RecordingPlan.record()`, or `record_notebook()` call inside it
    reports phases, staged states, restoration, and publication. Another export
    in the same operation raises `RuntimeError`.
    """

    def __init__(self) -> None:
        self._snapshot = ExportSnapshot(
            export_id=uuid.uuid4().hex,
            sequence=0,
            kind="created",
            phase="idle",
            outcome="pending",
            publication="pending",
            restoration="pending",
            completed=0,
            total=None,
            code=None,
        )
        self._subscriptions: set[_Subscription] = set()
        self._scope: anyio.CancelScope | None = None
        self._claimed = False
        self._joinable: tuple[int, Export] | None = None

    @property
    def snapshot(self) -> ExportSnapshot:
        return self._snapshot

    def _advance(self, kind: Kind, **changes: object) -> None:
        self._snapshot = snapshot = advance(self._snapshot, kind, **changes)
        for subscription in self._subscriptions:
            subscription.offer(snapshot)
        if snapshot.terminal:
            self._subscriptions.clear()

    async def run(self, work: Callable[[], Awaitable[T]]) -> T:
        """Await `work()` and return its result or raise its exception.

        Raises `ExportCancelled` when `cancel()` stopped the work.
        """
        if self._snapshot.outcome != "pending":
            raise RuntimeError("An export operation runs once.")
        if self._snapshot.cancel_requested:
            self._advance("finished", outcome="cancelled", code="cancelled")
            raise ExportCancelled
        token = _OPERATION.set(self)
        self._advance("started")
        outcome: Outcome = "failed"
        code: str | None = "internal_error"
        try:
            with anyio.CancelScope() as scope:
                self._scope = scope
                result = await work()
            if not scope.cancelled_caught:
                outcome, code = "succeeded", None
                return result
            outcome, code = "cancelled", "cancelled"
        except BaseException as error:
            if isinstance(error, anyio.get_cancelled_exc_class()):
                outcome, code = "cancelled", "cancelled"
            else:
                failure = classify(error)
                outcome = "cancelled" if failure.cancelled else "failed"
                code = failure.code
            raise
        finally:
            self._scope = None
            _OPERATION.reset(token)
            self._advance("finished", outcome=outcome, code=code)
        raise ExportCancelled

    def cancel(self) -> None:
        """Ask the operation to stop. Restoration and cleanup still finish first.

        The first request publishes a `cancel` snapshot with `cancel_requested`
        before the terminal one. Call it from the event loop thread. Repeated
        calls and calls after the operation finished do nothing.
        """
        if self._snapshot.terminal or self._snapshot.cancel_requested:
            return
        self._acknowledge_cancel()
        if self._scope is not None:
            self._scope.cancel()

    def _acknowledge_cancel(self) -> None:
        if not self._snapshot.terminal and not self._snapshot.cancel_requested:
            self._advance("cancel")

    @asynccontextmanager
    async def subscribe(
        self, *, limit: int = 64
    ) -> AsyncGenerator[AsyncIterator[ExportSnapshot], None]:
        """Yield the current snapshot, then each later one through the terminal snapshot.

        A subscriber that falls `limit` snapshots behind skips to the newest.
        Leaving the context stops delivery and leaves the operation running.
        """
        if type(limit) is not int or limit < 1:
            raise ValueError("limit must be a positive integer.")
        subscription = _Subscription(self._snapshot, limit)
        if not self._snapshot.terminal:
            self._subscriptions.add(subscription)
        try:
            yield subscription
        finally:
            self._subscriptions.discard(subscription)
            subscription.close()


class Export:
    """The reporter one export uses to advance its operation."""

    __slots__ = ("_operation",)

    def __init__(self, operation: ExportOperation | None) -> None:
        self._operation = operation

    def _advance(self, kind: Kind, **changes: object) -> None:
        operation = self._operation
        if operation is not None and not operation.snapshot.terminal:
            operation._advance(kind, **changes)

    def phase(self, phase: Phase) -> None:
        self._advance("phase", phase=phase)

    def planned(self, total: int) -> None:
        self._advance("progress", total=total, completed=0)

    def state(self, alias: str) -> None:
        """Name the state the recorder moves the notebook to and captures next."""
        self._advance("state", state=alias)

    def host(
        self,
        *,
        notebook_id: object = None,
        runtime_id: object = None,
        run_id: object = None,
    ) -> None:
        """Merge the IDs a host answer named. Values other than strings are ignored.

        A different notebook clears the runtime and run of the previous one.
        """
        operation = self._operation
        if operation is None:
            return
        current = operation.snapshot.host
        if isinstance(notebook_id, str) and notebook_id != current.notebook_id:
            current = HostIds(notebook_id)
        if isinstance(runtime_id, str) and runtime_id != current.runtime_id:
            current = HostIds(current.notebook_id, runtime_id)
        if isinstance(run_id, str):
            current = dataclasses.replace(current, run_id=run_id)
        if current != operation.snapshot.host:
            self._advance("host", host=current)

    def read_failure(self, read: str, error: BaseException, consequence: Consequence) -> None:
        """Report a failed named read in the current state with its redacted code."""
        operation = self._operation
        if operation is not None:
            state = operation.snapshot.state
            code = classify(error).code
            self._advance("read", failure=ReadFailure(state, read, code, consequence))

    def staged(self) -> None:
        operation = self._operation
        if operation is not None:
            self._advance("progress", completed=operation.snapshot.completed + 1, state=None)

    def restoration(self, restoration: Restoration) -> None:
        self._advance("restoration", restoration=restoration)

    def published(self, *, warnings: bool) -> None:
        self._advance(
            "publication", publication="committed_with_warnings" if warnings else "committed"
        )


DETACHED = Export(None)
_OPERATION: ContextVar[ExportOperation | None] = ContextVar("export_operation", default=None)


@contextmanager
def export(*, joinable: bool = False) -> Generator[Export, None, None]:
    """Claim the running operation's export for one recorder call.

    A `joinable` claim lets the owner's task enter its nested recorder once.
    Child tasks inherit the operation context when the host starts.
    """
    operation = _OPERATION.get()
    if operation is None or operation.snapshot.terminal:
        yield DETACHED
        return
    joined = operation._joinable
    if joined is not None and joined[0] == anyio.get_current_task().id:
        operation._joinable = None
        yield joined[1]
        return
    if operation._claimed:
        raise RuntimeError("An export operation owns one export.")
    operation._claimed = True
    reporter = Export(operation)
    operation._joinable = (anyio.get_current_task().id, reporter) if joinable else None
    try:
        yield reporter
    finally:
        operation._joinable = None


# The asyncio task that `settled()` runs an export in. Tasks the export starts
# inherit the value, so the check compares it with the current task.
_SETTLING: ContextVar[asyncio.Task[object] | None] = ContextVar("export_task", default=None)


async def settled(work: Callable[[], Awaitable[T]]) -> T:
    """Await `work()` and return only after its restoration and cleanup finished.

    The recorder shields restoration and cleanup with AnyIO cancel scopes.
    asyncio's `Task.cancel()`, which `asyncio.timeout()`, `asyncio.wait_for()`,
    and asyncio task groups call, passes through those shields. On asyncio the
    work therefore runs in its own task, and a cancellation of the caller
    cancels the work's scope through AnyIO. The caller waits until the work
    settles and then raises its own cancellation with the work's cleanup
    diagnostics, or the work's error. A level-triggered AnyIO cancellation that
    arrives after the work completed returns the result, as it would without
    the extra task. Nested calls in the work's task await `work()` directly.
    """
    try:
        caller = asyncio.current_task()
    except RuntimeError:
        caller = None
    if caller is None or _SETTLING.get() is caller:
        return await work()
    scope = anyio.CancelScope()
    finished: list[T] = []
    stopped: list[BaseException] = []

    async def own() -> None:
        _SETTLING.set(asyncio.current_task())
        with scope:
            try:
                finished.append(await work())
            except anyio.get_cancelled_exc_class() as error:
                stopped.append(error)
                raise

    task = asyncio.create_task(own())
    cancelled: BaseException | None = None
    try:
        await asyncio.wait((task,))
    except asyncio.CancelledError as error:
        cancelled = error
        scope.cancel()
        # The shield stops AnyIO from cancelling this wait again. Each native
        # cancellation arrives once and is already answered by `scope.cancel()`.
        with anyio.CancelScope(shield=True):
            while not task.done():
                with suppress(asyncio.CancelledError):
                    await asyncio.wait((task,))
    if task.cancelled():
        raise cancelled or asyncio.CancelledError()
    failure = task.exception()
    if failure is not None:
        raise failure
    if cancelled is None:
        return finished[0]
    if not finished:
        carry_cleanup_failures(stopped[0], cancelled)
    elif anyio.current_effective_deadline() == -math.inf:
        return finished[0]
    raise cancelled


__all__ = ["ExportOperation", "ExportSnapshot", "HostIds", "ReadFailure"]
