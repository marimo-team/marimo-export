from __future__ import annotations

import asyncio
import contextlib
import gc
import sys
import weakref
from dataclasses import dataclass
from pathlib import Path

import anyio
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from marimo_export import RecordingPlan, StateSpace
from marimo_export import record_notebook as record_notebook_api
from marimo_export._diagnostics import cleanup_failures
from marimo_export.errors import ExportCancelled, SpecError
from marimo_export.host import HostError, open_host
from marimo_export.host.marimo import MarimoLauncher
from marimo_export.operation import (
    ExportOperation,
    ExportSnapshot,
    HostIds,
    Kind,
    Phase,
    Publication,
    ReadFailure,
    Restoration,
    advance,
    export,
)
from marimo_export.recorder import ExtensionContext, RecordingPublicationWarning, record
from marimo_export.recorder._states import drive_states
from marimo_export.recording import Extension, Recording, open_recording
from test_record_notebook import snapshot_host
from test_recording_states import _mock_host, _ordinary_notebook, _result, _ScopedNotebook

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


@pytest.mark.asyncio
async def test_an_operation_owns_one_export(tmp_path: Path) -> None:
    operation = ExportOperation()

    async def work() -> None:
        async with snapshot_host() as host:
            await record(host, "book", tmp_path / "first")
            await record(host, "book", tmp_path / "second")

    with pytest.raises(RuntimeError, match="owns one export"):
        await operation.run(work)
    assert operation.snapshot.publication == "committed"
    assert not (tmp_path / "second").exists()


@pytest.mark.asyncio
async def test_a_nested_operation_owns_the_export_inside_it(tmp_path: Path) -> None:
    outer, inner = ExportOperation(), ExportOperation()

    async def export_book() -> None:
        async with snapshot_host() as host:
            await record(host, "book", tmp_path / "book")

    async def work() -> None:
        await inner.run(export_book)

    await outer.run(work)
    assert _row(inner.snapshot)[1:] == (
        "publish",
        "succeeded",
        "committed",
        "not_needed",
        1,
        1,
        None,
    )
    assert _row(outer.snapshot)[1:] == (
        "start",
        "succeeded",
        "unchanged",
        "not_needed",
        0,
        None,
        None,
    )


@pytest.mark.asyncio
async def test_record_reports_each_transition_with_its_wire_shape(tmp_path: Path) -> None:
    operation = ExportOperation()

    async def work():
        async with snapshot_host() as host:
            return await record(host, "book", tmp_path / "book")

    recording, seen = await _observe(operation, work)
    assert isinstance(recording, Recording)
    assert recording.default_state == "default"
    assert [update.sequence for update in seen] == list(range(len(seen)))
    assert [_row(update) for update in seen] == [
        ("created", "idle", "pending", "pending", "pending", 0, None, None),
        ("started", "start", "running", "pending", "pending", 0, None, None),
        ("phase", "baseline", "running", "pending", "pending", 0, None, None),
        ("host", "baseline", "running", "pending", "pending", 0, None, None),
        ("progress", "baseline", "running", "pending", "pending", 0, 1, None),
        ("phase", "capture", "running", "pending", "pending", 0, 1, None),
        ("state", "capture", "running", "pending", "pending", 0, 1, None),
        ("progress", "capture", "running", "pending", "pending", 1, 1, None),
        ("restoration", "capture", "running", "pending", "not_needed", 1, 1, None),
        ("phase", "verify", "running", "pending", "not_needed", 1, 1, None),
        ("phase", "publish", "running", "pending", "not_needed", 1, 1, None),
        ("publication", "publish", "running", "committed", "not_needed", 1, 1, None),
        ("finished", "publish", "succeeded", "committed", "not_needed", 1, 1, None),
    ]
    # The notebook has no runtime, so the host IDs name only the selected notebook.
    assert {update.host for update in seen[3:]} == {HostIds("book")}
    assert [update.state for update in seen] == [None] * 6 + ["default"] + [None] * 6


@pytest.mark.asyncio
async def test_a_failed_capture_reports_an_unchanged_publication(tmp_path: Path) -> None:
    async def fail(context: ExtensionContext):
        raise RuntimeError("render failed")

    target = tmp_path / "book"
    async with snapshot_host() as host:
        await record(host, "book", target)
        previous = (target / "recording.json").read_bytes()
        operation = ExportOperation()
        with pytest.raises(RuntimeError, match="render failed"):
            await operation.run(
                lambda: record(host, "book", target, extend_state=fail, replace=True)
            )
    assert _row(operation.snapshot) == (
        "finished",
        "capture",
        "failed",
        "unchanged",
        "not_needed",
        0,
        1,
        "internal_error",
    )
    assert (target / "recording.json").read_bytes() == previous


@pytest.mark.asyncio
async def test_a_required_read_failure_reports_the_host_problem_code(tmp_path: Path) -> None:
    from marimo_export import ReadSpec

    operation = ExportOperation()
    async with snapshot_host(failures="problem") as host:
        with pytest.raises(HostError):
            await operation.run(
                lambda: record(
                    host, "book", tmp_path / "book", reads={"p": ReadSpec("total", "/missing")}
                )
            )
    assert (operation.snapshot.phase, operation.snapshot.code) == ("capture", "not_found")


@pytest.mark.asyncio
async def test_a_publication_warning_reports_a_committed_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(path: Path):
        raise OSError("parent sync failed")

    monkeypatch.setattr("marimo_export.delivery._sync_directory", fail)
    operation = ExportOperation()
    async with snapshot_host() as host:
        with pytest.warns(RecordingPublicationWarning):
            await operation.run(lambda: record(host, "book", tmp_path / "book"))
    assert operation.snapshot.publication == "committed_with_warnings"
    assert operation.snapshot.outcome == "succeeded"


@pytest.mark.asyncio
async def test_native_cancellation_after_commit_keeps_a_verified_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from marimo_export.delivery import StagedDelivery

    operation = ExportOperation()
    destination = tmp_path / "book"
    commit = StagedDelivery.commit

    def cancel_after_commit(delivery):
        result = commit(delivery)
        task.cancel()
        return result

    monkeypatch.setattr(StagedDelivery, "commit", cancel_after_commit)
    async with snapshot_host() as host:
        task = asyncio.create_task(operation.run(lambda: record(host, "book", destination)))
        with pytest.raises(asyncio.CancelledError):
            await task
    assert (operation.snapshot.outcome, operation.snapshot.publication) == (
        "cancelled",
        "committed",
    )
    open_recording(destination).verify()


@pytest.mark.asyncio
async def test_cancelling_a_capture_keeps_the_destination_absent(tmp_path: Path) -> None:
    operation = ExportOperation()

    async def hang(context: ExtensionContext):
        operation.cancel()
        await anyio.sleep_forever()
        raise AssertionError("the cancelled extension resumed")

    async with snapshot_host() as host:
        error, seen = await _observe(
            operation, lambda: record(host, "book", tmp_path / "book", extend_state=hang)
        )
    assert isinstance(error, ExportCancelled)
    acknowledged = next(update for update in seen if update.cancel_requested)
    assert (acknowledged.kind, acknowledged.outcome, acknowledged.state) == (
        "cancel",
        "running",
        "default",
    )
    assert acknowledged.sequence < operation.snapshot.sequence
    assert _row(operation.snapshot) == (
        "finished",
        "capture",
        "cancelled",
        "unchanged",
        "not_needed",
        0,
        1,
        "cancelled",
    )
    assert (operation.snapshot.cancel_requested, operation.snapshot.state) == (True, "default")
    assert not (tmp_path / "book").exists()


@pytest.mark.asyncio
async def test_a_caller_cancellation_is_not_an_acknowledged_request() -> None:
    operation = ExportOperation()

    async def work() -> None:
        await anyio.sleep_forever()

    with anyio.move_on_after(0.01):
        await operation.run(work)
    assert (operation.snapshot.outcome, operation.snapshot.cancel_requested) == (
        "cancelled",
        False,
    )


class _Shielded:
    """An extension that holds the export inside an AnyIO shield until released."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.finished = False

    async def __call__(self, context: ExtensionContext) -> dict[str, Extension]:
        with anyio.CancelScope(shield=True):
            self.entered.set()
            await self.release.wait()
            await asyncio.sleep(0)
            self.finished = True
        return {}


async def _cancel_inside(step: _Shielded, task: asyncio.Task[object], times: int = 1) -> None:
    await step.entered.wait()
    for _ in range(times):
        task.cancel()
        await asyncio.sleep(0)
    step.release.set()


@pytest.mark.asyncio
async def test_a_native_task_cancel_waits_for_the_shielded_export_step(tmp_path: Path) -> None:
    step = _Shielded()
    async with snapshot_host() as host:
        task = asyncio.create_task(record(host, "book", tmp_path / "book", extend_state=step))
        await _cancel_inside(step, task, times=3)
        with pytest.raises(asyncio.CancelledError):
            await task
    assert step.finished
    assert not (tmp_path / "book").exists()


@pytest.mark.skipif(sys.version_info < (3, 11), reason="asyncio.timeout() is new in 3.11")
@pytest.mark.asyncio
async def test_an_asyncio_timeout_during_a_shielded_step_still_raises_timeout_error(
    tmp_path: Path,
) -> None:
    step = _Shielded()
    async with snapshot_host() as host:

        async def expire() -> None:
            await step.entered.wait()
            deadline.reschedule(asyncio.get_running_loop().time())
            await asyncio.sleep(0.01)
            step.release.set()

        with pytest.raises(TimeoutError):
            async with asyncio.timeout(None) as deadline, anyio.create_task_group() as group:
                group.start_soon(expire)
                await record(host, "book", tmp_path / "book", extend_state=step)
        task = asyncio.current_task()
        assert task is not None and task.cancelling() == 0
    assert step.finished


@pytest.mark.asyncio
async def test_an_anyio_cancellation_during_a_shielded_step_is_caught_by_its_scope(
    tmp_path: Path,
) -> None:
    step = _Shielded()
    async with snapshot_host() as host:
        with anyio.CancelScope() as scope:

            async def cancel() -> None:
                await step.entered.wait()
                scope.cancel()
                with anyio.CancelScope(shield=True):
                    await asyncio.sleep(0.01)
                step.release.set()

            async with anyio.create_task_group() as group:
                group.start_soon(cancel)
                await record(host, "book", tmp_path / "book", extend_state=step)
    assert scope.cancelled_caught
    assert step.finished
    assert not (tmp_path / "book").exists()


@pytest.mark.asyncio
async def test_a_native_cancel_raises_the_error_the_export_ended_with(tmp_path: Path) -> None:
    failure = RuntimeError("extension cleanup failed")

    async def fail(context: ExtensionContext) -> dict[str, Extension]:
        with anyio.CancelScope(shield=True):
            entered.set()
            await release.wait()
        raise failure

    entered, release = asyncio.Event(), asyncio.Event()
    async with snapshot_host() as host:
        task = asyncio.create_task(record(host, "book", tmp_path / "book", extend_state=fail))
        await entered.wait()
        task.cancel()
        await asyncio.sleep(0)
        release.set()
        with pytest.raises(RuntimeError) as caught:
            await task
    assert caught.value is failure


@pytest.mark.asyncio
async def test_a_recording_started_by_a_task_of_another_export_settles_on_its_own(
    tmp_path: Path,
) -> None:
    inner = _Shielded()
    started: list[asyncio.Task[object]] = []

    async with snapshot_host() as first, snapshot_host() as second:

        async def spawn(context: ExtensionContext) -> dict[str, Extension]:
            started.append(
                asyncio.create_task(record(second, "book", tmp_path / "inner", extend_state=inner))
            )
            return {}

        await record(first, "book", tmp_path / "outer", extend_state=spawn)
        await _cancel_inside(inner, started[0])
        with pytest.raises(asyncio.CancelledError):
            await started[0]
    assert inner.finished
    assert open_recording(tmp_path / "outer").default_state == "default"
    assert not (tmp_path / "inner").exists()


async def _drive(
    host, states, *, ordinary, moves=None, after=None, restore=True
) -> ExportOperation:
    operation = ExportOperation()

    async def work() -> None:
        with export() as reporter:
            reporter.phase("capture")
            async with drive_states(
                host, "n", states, ordinary=ordinary, restore=restore, export=reporter
            ) as driver:
                for inputs in moves or [inputs for _, inputs in driver.visits]:
                    await driver.move(inputs)
                if after is not None:
                    after()

    async with host:
        with contextlib.suppress(HostError):
            await operation.run(work)
    return operation


@pytest.mark.asyncio
async def test_restoration_reports_restored_inputs() -> None:
    notebook = _ScopedNotebook({"a": 0, "c": 0})
    states = StateSpace(default_state="base", states={"base": {}, "high": {"c": 1}})
    operation = await _drive(_mock_host(notebook), states, ordinary=())
    assert notebook.controls["c"].python == 0
    assert (operation.snapshot.phase, operation.snapshot.restoration) == ("restore", "restored")


@pytest.mark.asyncio
async def test_restoration_reports_an_author_edit_as_a_conflict() -> None:
    notebook, host, states = _ordinary_notebook()
    operation = await _drive(
        host,
        states,
        moves=[{"a": 0, "b": 0, "c": 2, "d": 1, "s": 1}],
        ordinary=("s",),
        after=lambda: notebook.set_values({"c": 3}, "author"),
    )
    assert notebook.controls["c"].python == 3
    snapshot = operation.snapshot
    assert (snapshot.outcome, snapshot.restoration, snapshot.code) == (
        "failed",
        "conflict",
        "conflict",
    )


@pytest.mark.asyncio
async def test_an_unrestored_export_reports_skipped_restoration() -> None:
    notebook = _ScopedNotebook({"a": 0, "c": 0})
    states = StateSpace(default_state="base", states={"base": {}, "high": {"c": 1}})
    operation = await _drive(_mock_host(notebook), states, ordinary=(), restore=False)
    assert notebook.controls["c"].python == 1
    assert operation.snapshot.restoration == "skipped"


_SLIDER = """import marimo
app = marimo.App()


@app.cell
def _():
    import marimo as mo
    return (mo,)


@app.cell
def _(mo):
    count = mo.ui.slider(1, 4, value=2)
    count
    return (count,)


@app.cell
def _(count):
    total = count.value * 3
    total
    return (total,)
"""


@pytest.mark.application
@pytest.mark.asyncio
async def test_record_notebook_reports_its_owned_host_lifecycle(tmp_path: Path) -> None:
    source = tmp_path / "chart.py"
    source.write_text(_SLIDER, encoding="utf-8")
    plan = RecordingPlan(
        states=StateSpace(default_state="current", states={"current": {}}, matrix={"count": [2, 4]})
    )
    operation = ExportOperation()
    recording, seen = await _observe(
        operation,
        lambda: record_notebook_api(
            source,
            tmp_path / "recorded",
            plan=plan,
            launcher=MarimoLauncher((sys.executable, "-m", "marimo")),
        ),
    )
    assert isinstance(recording, Recording)
    recording.verify()
    assert [update.phase for update in seen if update.kind == "phase"] == [
        "launch",
        "run",
        "baseline",
        "capture",
        "verify",
        "publish",
        "cleanup",
    ]
    assert [update.completed for update in seen if update.kind == "progress"] == [0, 1, 2]
    assert _row(operation.snapshot) == (
        "finished",
        "cleanup",
        "succeeded",
        "committed",
        "skipped",
        2,
        2,
        None,
    )
    # The owned host's first run is the only run, and the copy's IDs persist.
    first_run = next(update.host for update in seen if update.host.run_id is not None)
    assert first_run.notebook_id is not None and first_run.runtime_id is not None
    assert operation.snapshot.host == first_run


@pytest.mark.application
@pytest.mark.asyncio
async def test_a_failed_owned_run_reports_its_correlated_run_failure(tmp_path: Path) -> None:
    source = tmp_path / "broken.py"
    source.write_text(
        'import marimo\napp = marimo.App()\n\n\n@app.cell\ndef _():\n    raise ValueError("x")\n',
        encoding="utf-8",
    )
    operation = ExportOperation()
    with pytest.raises(HostError, match="run failed"):
        await operation.run(
            lambda: record_notebook_api(
                source,
                tmp_path / "recorded",
                launcher=MarimoLauncher((sys.executable, "-m", "marimo")),
            )
        )
    assert _row(operation.snapshot) == (
        "finished",
        "cleanup",
        "failed",
        "unchanged",
        "not_needed",
        0,
        None,
        "run_failed",
    )
    assert not (tmp_path / "recorded").exists()


@pytest.mark.application
@pytest.mark.asyncio
async def test_a_borrowed_export_restores_the_inputs_it_moved(tmp_path: Path) -> None:
    source = tmp_path / "chart.py"
    source.write_text(_SLIDER, encoding="utf-8")
    states = StateSpace(default_state="current", states={"current": {}, "high": {"count": 4}})
    async with open_host(source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (book,),
    ):
        await host.start(book)
        await host.run_cells(book)
        operation = ExportOperation()
        await operation.run(lambda: record(host, book, tmp_path / "recorded", states=states))
    assert _row(operation.snapshot) == (
        "finished",
        "publish",
        "succeeded",
        "committed",
        "restored",
        2,
        2,
        None,
    )


_ORDINARY = """import marimo
app = marimo.App()


@app.cell
def _():
    scale = 1
    return (scale,)


@app.cell
def _(scale):
    total = {"value": scale * 3, **({} if scale == 2 else {"extra": scale})}
    total
    return (total,)
"""

_SCALES = StateSpace(
    default_state="base", states={"base": {}, "double": {"scale": 2}, "triple": {"scale": 3}}
)


@pytest.mark.application
@pytest.mark.asyncio
async def test_snapshots_name_each_state_run_and_its_optional_read_failures(
    tmp_path: Path,
) -> None:
    from marimo_export import ReadSpec

    source = tmp_path / "scaled.py"
    source.write_text(_ORDINARY, encoding="utf-8")
    reads = {
        "total": ReadSpec("total", accept=("application/json",)),
        "extra": ReadSpec("total", "/extra", accept=("application/json",)),
        "unbound": ReadSpec("nothing", accept=("application/json",)),
    }
    async with open_host(source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (book,),
    ):
        await host.start(book)
        await host.run_cells(book)
        operation = ExportOperation()
        recording, seen = await _observe(
            operation,
            lambda: record(
                host,
                book,
                tmp_path / "recorded",
                states=_SCALES,
                ordinary=("scale",),
                reads=reads,
                record_read_problems=True,
            ),
        )
    assert isinstance(recording, Recording)
    recording.verify()
    runs = {
        update.state: update.host.run_id
        for update in seen
        if update.kind == "host" and update.host.run_id is not None
    }
    assert runs.keys() == {"double", "triple"}
    assert len(set(runs.values())) == 2
    final = operation.snapshot
    assert (final.outcome, final.restoration, final.state) == ("succeeded", "restored", None)
    # Restoration runs once more and leaves the last state's run in place.
    assert final.host.run_id == runs["triple"]
    assert final.host.notebook_id == book and final.host.runtime_id is not None
    assert final.read_failures == (
        ReadFailure("base", "unbound", "not_found", "omitted"),
        ReadFailure("double", "extra", "not_found", "recorded"),
        ReadFailure("double", "unbound", "not_found", "omitted"),
        ReadFailure("triple", "unbound", "not_found", "omitted"),
    )
    assert final.read_failure_count == 4


@pytest.mark.application
@pytest.mark.asyncio
async def test_a_fatal_read_reports_its_state_and_run_through_restoration(
    tmp_path: Path,
) -> None:
    from marimo_export import ReadSpec

    source = tmp_path / "scaled.py"
    source.write_text(_ORDINARY, encoding="utf-8")
    async with open_host(source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (book,),
    ):
        await host.start(book)
        await host.run_cells(book)
        operation = ExportOperation()
        error, seen = await _observe(
            operation,
            lambda: record(
                host,
                book,
                tmp_path / "recorded",
                states=_SCALES,
                ordinary=("scale",),
                reads={"extra": ReadSpec("total", "/extra", accept=("application/json",))},
            ),
        )
    assert isinstance(error, HostError) and error.code == "not-found"
    final = operation.snapshot
    double_run = next(
        update.host.run_id for update in seen if update.kind == "host" and update.state == "double"
    )
    assert (final.outcome, final.code, final.restoration) == ("failed", "not_found", "restored")
    assert (final.phase, final.state, final.completed, final.total) == ("restore", "double", 1, 3)
    assert final.host.run_id == double_run
    assert final.read_failures == (ReadFailure("double", "extra", "not_found", "fatal"),)
    assert not (tmp_path / "recorded").exists()


async def _cancel_during_restoration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cancel
) -> tuple[ExportOperation, object, object, BaseException]:
    source = tmp_path / "scaled.py"
    source.write_text(_ORDINARY, encoding="utf-8")
    async with open_host(source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (book,),
    ):
        await host.start(book)
        await host.run_cells(book)
        baseline = await _result(host, book, "total")
        operation = ExportOperation()
        edit = host.edit

        async def edit_then_cancel(*args, **kwargs):
            if operation.snapshot.phase == "restore":
                cancel()
                await asyncio.sleep(0)
            return await edit(*args, **kwargs)

        monkeypatch.setattr(host, "edit", edit_then_cancel)
        with pytest.raises(BaseException) as caught:
            await operation.run(
                lambda: record(
                    host, book, tmp_path / "recorded", states=_SCALES, ordinary=("scale",)
                )
            )
        after = await _result(host, book, "total")
    return operation, baseline, after, caught.value


@pytest.mark.application
@pytest.mark.asyncio
async def test_a_native_cancel_during_restoration_returns_the_borrowed_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = asyncio.current_task()
    assert task is not None
    operation, baseline, after, error = await _cancel_during_restoration(
        tmp_path, monkeypatch, task.cancel
    )
    assert isinstance(error, asyncio.CancelledError)
    assert cleanup_failures(error) == ()
    assert after == baseline
    final = operation.snapshot
    assert (final.outcome, final.restoration, final.publication) == (
        "cancelled",
        "restored",
        "unchanged",
    )
    assert not (tmp_path / "recorded").exists()


@pytest.mark.application
@pytest.mark.skipif(sys.version_info < (3, 11), reason="asyncio.timeout() is new in 3.11")
@pytest.mark.asyncio
async def test_an_asyncio_timeout_during_restoration_returns_the_borrowed_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(None) as deadline:
            loop = asyncio.get_running_loop()
            operation, baseline, after, error = await _cancel_during_restoration(
                tmp_path, monkeypatch, lambda: deadline.reschedule(loop.time())
            )
            assert isinstance(error, asyncio.CancelledError)
            raise error
    assert after == baseline
    assert operation.snapshot.restoration == "restored"
