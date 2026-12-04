from __future__ import annotations

import gc
import weakref
from dataclasses import dataclass

import anyio
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from marimo_export.errors import ExportCancelled, SpecError
from marimo_export.host import HostError
from marimo_export.operation import (
    ExportOperation,
    ExportSnapshot,
    Kind,
    Phase,
    Publication,
    ReadFailure,
    Restoration,
    advance,
    export,
)

_FIELDS = (
    "kind",
    "phase",
    "outcome",
    "publication",
    "restoration",
    "completed",
    "total",
    "code",
)


def _row(snapshot: ExportSnapshot) -> tuple[object, ...]:
    wire = snapshot.wire()
    return tuple(wire[name] for name in _FIELDS)


async def _observe(operation: ExportOperation, work, *, limit: int = 64, scope=None):
    """Run `work` under `operation` and return the result or error with every update.

    Cancelling `scope` cancels the caller of `run()` and leaves the subscriber running.
    """
    seen: list[ExportSnapshot] = []
    outcome: list[object] = [None]
    async with operation.subscribe(limit=limit) as updates, anyio.create_task_group() as group:

        async def collect() -> None:
            async for update in updates:
                seen.append(update)

        group.start_soon(collect)
        with scope or anyio.CancelScope():
            try:
                outcome[0] = await operation.run(work)
            except Exception as error:
                outcome[0] = error
    return outcome[0], seen


def test_an_idle_operation_reports_version_1_with_sequence_0() -> None:
    wire = ExportOperation().snapshot.wire()
    export_id = wire.pop("export_id")
    assert isinstance(export_id, str) and len(export_id) == 32
    assert wire == {
        "version": 1,
        "sequence": 0,
        "kind": "created",
        "phase": "idle",
        "outcome": "pending",
        "publication": "pending",
        "restoration": "pending",
        "completed": 0,
        "total": None,
        "code": None,
        "state": None,
        "host": {"notebook_id": None, "runtime_id": None, "run_id": None},
        "read_failures": [],
        "read_failure_count": 0,
        "cancel_requested": False,
    }


def test_snapshots_are_immutable() -> None:
    snapshot = ExportOperation().snapshot
    with pytest.raises(AttributeError):
        setattr(snapshot, "sequence", 4)  # noqa: B010


@pytest.mark.parametrize(
    ("kind", "changes"),
    [
        ("phase", {"phase": "capture"}),
        ("progress", {"total": 1, "completed": 0}),
        ("restoration", {"restoration": "restored"}),
        ("publication", {"publication": "committed"}),
    ],
)
def test_a_pending_operation_takes_no_progress(kind: Kind, changes: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        advance(ExportOperation().snapshot, kind, **changes)


def test_a_running_operation_refuses_out_of_order_and_repeated_reports() -> None:
    running = advance(ExportOperation().snapshot, "started")
    capture = advance(running, "phase", phase="capture")
    planned = advance(capture, "progress", total=2, completed=0)
    illegal: list[tuple[Kind, dict[str, object]]] = [
        ("phase", {"phase": "baseline"}),
        ("phase", {"phase": "capture"}),
        ("progress", {"total": 3, "completed": 1}),
        ("progress", {"completed": 3}),
        ("progress", {"completed": -1}),
        ("publication", {"publication": "unchanged"}),
        ("restoration", {"restoration": "pending"}),
        ("finished", {"outcome": "failed", "code": None}),
        ("finished", {"outcome": "succeeded", "code": "conflict"}),
        ("started", {}),
    ]
    for kind, changes in illegal:
        with pytest.raises(ValueError):
            advance(planned, kind, **changes)
    restored = advance(planned, "restoration", restoration="restored")
    with pytest.raises(ValueError):
        advance(restored, "restoration", restoration="conflict")
    finished = advance(restored, "finished", outcome="succeeded", code=None)
    with pytest.raises(ValueError):
        advance(finished, "phase", phase="cleanup")


@dataclass(frozen=True)
class _Script:
    phases: tuple[Phase, ...]
    total: int | None
    staged: int
    restoration: Restoration | None
    published: Publication | None
    ending: str
    late_reports: bool


_ORDER: tuple[Phase, ...] = (
    "launch",
    "run",
    "baseline",
    "capture",
    "restore",
    "verify",
    "publish",
    "cleanup",
)


@st.composite
def _scripts(draw) -> _Script:
    phases = tuple(p for p in _ORDER if draw(st.booleans()))
    total = draw(st.none() | st.integers(0, 6))
    staged = 0 if total is None else draw(st.integers(0, total))
    return _Script(
        phases,
        total,
        staged,
        draw(st.none() | st.sampled_from(["not_needed", "restored", "skipped", "conflict"])),
        draw(st.none() | st.sampled_from(["committed", "committed_with_warnings"])),
        draw(st.sampled_from(["return", "raise", "cancel", "outer-cancel"])),
        draw(st.booleans()),
    )


async def _play(script: _Script, limit: int) -> tuple[ExportOperation, list[ExportSnapshot]]:
    operation = ExportOperation()
    late: list[object] = []
    caller = anyio.CancelScope()

    async with anyio.create_task_group() as outer:

        async def work() -> str:
            with export() as reporter:
                if script.late_reports:
                    # A task that inherits the operation and outlives it.
                    outer.start_soon(_report_late, reporter, operation, late)
                for phase in script.phases:
                    reporter.phase(phase)
                    await anyio.sleep(0)
                if script.total is not None:
                    reporter.planned(script.total)
                    for _ in range(script.staged):
                        reporter.staged()
                if script.restoration is not None:
                    reporter.restoration(script.restoration)
                if script.published is not None:
                    reporter.published(warnings=script.published != "committed")
            if script.ending == "raise":
                raise HostError("conflict", "The notebook changed.")
            if script.ending == "cancel":
                operation.cancel()
                operation.cancel()
                await anyio.sleep(0)
            if script.ending == "outer-cancel":
                caller.cancel()
                await anyio.sleep(0)
            return "done"

        # A subscriber that never receives the terminal snapshot fails here instead of hanging.
        with anyio.fail_after(5):
            _, seen = await _observe(operation, work, limit=limit, scope=caller)
    assert late == ([operation.snapshot] if script.late_reports else [])
    return operation, seen


async def _report_late(reporter, operation: ExportOperation, late: list[object]) -> None:
    with anyio.CancelScope(shield=True):
        while not operation.snapshot.terminal:
            await anyio.sleep(0)
        final = operation.snapshot
        reporter.phase("cleanup")
        reporter.staged()
        with export() as inherited:
            inherited.restoration("conflict")
        late.append(operation.snapshot if operation.snapshot == final else None)


@settings(max_examples=300, deadline=None)
@given(_scripts(), st.integers(1, 8))
def test_subscribers_see_ordered_complete_snapshots_ending_at_the_terminal_one(
    script: _Script, limit: int
) -> None:
    operation, seen = anyio.run(_play, script, limit)
    final = operation.snapshot
    sequences = [snapshot.sequence for snapshot in seen]
    assert sequences == sorted(set(sequences))
    assert seen[-1] == final and final.terminal and final.kind == "finished"
    assert all(snapshot.export_id == final.export_id for snapshot in seen)
    if final.sequence < limit:
        # No subscriber fell behind, so it saw every transition.
        assert sequences == list(range(final.sequence + 1))
    expected_outcome, expected_code = {
        "return": ("succeeded", None),
        "raise": ("failed", "conflict"),
        "cancel": ("cancelled", "cancelled"),
        "outer-cancel": ("cancelled", "cancelled"),
    }[script.ending]
    assert (final.outcome, final.code) == (expected_outcome, expected_code)
    assert final.phase == (script.phases[-1] if script.phases else "start")
    assert (final.completed, final.total) == (script.staged, script.total)
    assert final.publication == (script.published or "unchanged")
    assert final.restoration == (script.restoration or "not_needed")
    assert final.cancel_requested == (script.ending == "cancel")
    acknowledged = [snapshot for snapshot in seen if snapshot.kind == "cancel"]
    assert all(snapshot.outcome == "running" for snapshot in acknowledged)


def test_a_state_keeps_its_alias_until_the_recorder_stages_it() -> None:
    capture = advance(advance(ExportOperation().snapshot, "started"), "phase", phase="capture")
    capture = advance(capture, "progress", total=2, completed=0)
    with pytest.raises(ValueError):
        advance(capture, "state", state=None)
    high = advance(capture, "state", state="high")
    restoring = advance(high, "phase", phase="restore")
    assert restoring.state == "high"
    assert advance(high, "progress", completed=1, state=None).state is None
    with pytest.raises(ValueError):
        advance(restoring, "state", state="low")
    with pytest.raises(ValueError):
        advance(high, "phase", phase="verify", state=None)


def test_read_failures_keep_the_earliest_ones_and_count_every_one() -> None:
    operation = ExportOperation()

    async def work() -> None:
        with export() as reporter:
            reporter.phase("capture")
            reporter.planned(1)
            reporter.state("high")
            for index in range(40):
                reporter.read_failure(
                    f"r{index}", HostError("not-found", "Bearer secret"), "recorded"
                )
            reporter.read_failure("leak", HostError("token-secret", "Bearer secret"), "fatal")

    anyio.run(operation.run, work)
    snapshot = operation.snapshot
    assert snapshot.read_failure_count == 41
    assert [failure.read for failure in snapshot.read_failures] == [f"r{i}" for i in range(32)]
    assert snapshot.read_failures[0] == ReadFailure("high", "r0", "not_found", "recorded")
    assert "secret" not in str(snapshot.wire())


@pytest.mark.asyncio
async def test_inherited_tasks_cannot_claim_the_owned_hosts_recorder() -> None:
    operation = ExportOperation()
    joined: list[object] = []

    async def join() -> None:
        try:
            with export() as reporter:
                joined.append(reporter)
                await anyio.sleep(0)
        except RuntimeError as error:
            joined.append(str(error))

    async def work() -> None:
        with export(joinable=True) as outer:
            async with anyio.create_task_group() as group:
                group.start_soon(join)
                group.start_soon(join)
            assert joined == ["An export operation owns one export."] * 2
            await join()
            assert joined[2] is outer
        await join()
        assert joined[3] == "An export operation owns one export."

    await operation.run(work)
    assert operation.snapshot.outcome == "succeeded"


@pytest.mark.asyncio
async def test_a_lagging_subscriber_skips_to_the_newest_snapshot() -> None:
    operation = ExportOperation()

    async def work() -> None:
        with export() as reporter:
            reporter.planned(5)
            for _ in range(5):
                reporter.staged()

    async with operation.subscribe(limit=2) as updates:
        await operation.run(work)
        with anyio.fail_after(5):
            seen = [(update.sequence, update.kind) async for update in updates]
    # The run publishes sequences 1 to 8 without yielding. A full buffer of two
    # is replaced by the newest snapshot each time.
    assert seen == [(8, "finished")]


@pytest.mark.asyncio
async def test_a_late_subscriber_receives_the_terminal_snapshot_and_ends() -> None:
    operation = ExportOperation()

    async def work() -> int:
        return 4

    assert await operation.run(work) == 4
    for _ in range(2):
        async with operation.subscribe() as updates:
            assert [update async for update in updates] == [operation.snapshot]
    assert operation.snapshot.outcome == "succeeded"


@pytest.mark.asyncio
async def test_closing_a_subscriber_leaves_the_operation_running_and_unreferenced() -> None:
    operation = ExportOperation()
    release = anyio.Event()

    async def work() -> str:
        await release.wait()
        return "done"

    async with anyio.create_task_group() as group:

        async def run() -> None:
            assert await operation.run(work) == "done"

        group.start_soon(run)
        await anyio.sleep(0)
        async with operation.subscribe() as updates:
            first = await updates.__anext__()
            held = weakref.ref(updates)
        assert first.outcome == "running"
        del updates
        gc.collect()
        assert held() is None
        release.set()
    assert operation.snapshot.outcome == "succeeded"


@pytest.mark.asyncio
async def test_run_returns_the_result_and_reraises_the_original_error() -> None:
    error = HostError("run-failed", "The notebook cell run failed or was cancelled.")

    async def fail() -> None:
        raise error

    failed = ExportOperation()
    with pytest.raises(HostError) as caught:
        await failed.run(fail)
    assert caught.value is error
    assert (failed.snapshot.outcome, failed.snapshot.code) == ("failed", "run_failed")
    with pytest.raises(RuntimeError, match="runs once"):
        await failed.run(fail)


@pytest.mark.asyncio
async def test_a_host_chosen_problem_code_reports_a_generic_host_code() -> None:
    async def fail() -> None:
        raise HostError("token-abc123-leaked", "Bearer abc123", status=500)

    operation = ExportOperation()
    with pytest.raises(HostError):
        await operation.run(fail)
    assert operation.snapshot.code == "host_error"
    assert "abc123" not in str(operation.snapshot.wire())


@pytest.mark.asyncio
async def test_spec_and_argument_failures_report_cli_codes() -> None:
    for error, code in [
        (SpecError("Invalid plan."), "spec_invalid"),
        (ValueError("bad"), "invalid_arguments"),
        (OSError("disk"), "environment_error"),
        (RuntimeError("bug"), "internal_error"),
    ]:

        async def fail(error: Exception = error) -> None:
            raise error

        operation = ExportOperation()
        with pytest.raises(type(error)):
            await operation.run(fail)
        assert (operation.snapshot.outcome, operation.snapshot.code) == ("failed", code)


@pytest.mark.asyncio
async def test_cancel_before_run_finishes_without_calling_the_work() -> None:
    operation = ExportOperation()
    operation.cancel()
    operation.cancel()
    called = False

    async def work() -> None:
        nonlocal called
        called = True

    with pytest.raises(ExportCancelled):
        await operation.run(work)
    assert not called
    assert _row(operation.snapshot) == (
        "finished",
        "idle",
        "cancelled",
        "unchanged",
        "not_needed",
        0,
        None,
        "cancelled",
    )


@pytest.mark.asyncio
async def test_cancel_publishes_the_terminal_snapshot_after_guarded_cleanup() -> None:
    operation = ExportOperation()
    cleaned: list[bool] = []

    async def work() -> None:
        try:
            await anyio.sleep_forever()
        finally:
            with anyio.CancelScope(shield=True):
                await anyio.sleep(0.01)
                cleaned.append(operation.snapshot.terminal)

    async with anyio.create_task_group() as group:

        async def cancel_soon() -> None:
            await anyio.sleep(0.01)
            operation.cancel()

        group.start_soon(cancel_soon)
        error, seen = await _observe(operation, work)
    assert isinstance(error, ExportCancelled)
    assert cleaned == [False]
    assert seen[-1].outcome == "cancelled"
    operation.cancel()
    assert operation.snapshot == seen[-1]


@pytest.mark.asyncio
async def test_outer_cancellation_propagates_and_reports_cancelled() -> None:
    operation = ExportOperation()

    async def work() -> None:
        await anyio.sleep_forever()

    with anyio.move_on_after(0.01):
        await operation.run(work)
    assert (operation.snapshot.outcome, operation.snapshot.code) == ("cancelled", "cancelled")
