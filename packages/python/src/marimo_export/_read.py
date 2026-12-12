"""Read one value from a live notebook through its host's value reader."""

from __future__ import annotations

from collections.abc import Sequence

import anyio
import msgspec

from marimo_export.host import HostClient, HostError, MediaHandle
from marimo_export.host import Revision as HostRevision
from marimo_export.host.experimental import HostDrivers, require_driver, resolve_drivers
from marimo_export.recording import MediaInfo, MediaValue, ReadInfo, Revision, SourceInfo
from marimo_export.values import ReadSpec, Rules


async def read(
    host: HostClient,
    notebook_id: str,
    spec: ReadSpec,
    *,
    rules: Sequence[Rules] = (),
    drivers: HostDrivers | None = None,
    max_bytes: int = 64 * 1024 * 1024,
) -> tuple[ReadInfo, MediaValue]:
    """Answer `spec` from the notebook's current value, as a recording answers a named read.

    The read binds the variable revision it observes in the notebook snapshot,
    passes that revision to the value reader, and verifies the answer names
    the same variable and revision before it fetches media. It applies the
    pointer and transform where the value lives, and represents the result
    with `rules` ahead of the default rules. The bound value reader's `check`
    refuses the read before it runs when the reader cannot serve it. `drivers`
    overrides the adapters' drivers. A failed conversion raises `HostError`
    whose `problem` names the failing `path`, `value_type`, `accept`,
    `available` media types, and a `fix`.
    """
    if not isinstance(spec, ReadSpec):
        raise TypeError("spec must be a ReadSpec.")
    session_rules = tuple(rules)
    if isinstance(rules, Rules) or any(not isinstance(item, Rules) for item in session_rules):
        raise TypeError("rules must be a sequence of Rules.")
    resolved = await resolve_drivers(host, notebook_id, drivers=drivers)
    reader = require_driver(resolved.values, "read variable values")
    reader.check({spec.variable: spec}, session_rules)
    variable = next(
        (
            event.data["variable"]
            for event in await host.snapshot(notebook_id, kinds=("variable",))
            if event.kind == "variable" and event.data["variable"]["name"] == spec.variable
        ),
        None,
    )
    if variable is None:
        raise HostError("not-found", f"The notebook has no variable {spec.variable!r}.")
    try:
        observed = msgspec.convert(variable["revision"], type=HostRevision)
    except (KeyError, msgspec.ValidationError) as error:
        raise HostError("invalid-response", "The variable has an invalid revision.") from error
    variable_id = variable["id"]
    try:
        with anyio.fail_after(host.timeout):
            answer = await reader.read(
                notebook_id,
                variable_id,
                variable_name=spec.variable,
                revision=observed,
                pointer=spec.pointer,
                transform=spec.transform,
                accept=spec.accept,
                size=spec.size,
                rules=session_rules,
                max_bytes=max_bytes,
            )
            # The revision binds the read before this client fetches media.
            if answer.variable_id != variable_id or answer.revision != observed:
                raise HostError("conflict", f"Variable {spec.variable!r} changed during the read.")
            content = answer.content
            data = (
                await reader.read_media(notebook_id, content, max_bytes=max_bytes)
                if isinstance(content, MediaHandle)
                else content.decoded()
            )
    except TimeoutError as error:
        raise HostError("timeout", "The host value read timed out.") from error
    revision = Revision(answer.revision.execution_id, answer.revision.update)
    transform = spec.transform
    info = ReadInfo(
        variable=spec.variable,
        variable_id=answer.variable_id,
        pointer=spec.pointer,
        transform=None if transform is None else SourceInfo(transform.language, transform.sha256),
        accept=spec.accept,
        accepted=answer.accepted,
        revision=revision,
        media=MediaInfo(content.mimetype, len(data), content.width, content.height),
    )
    return info, MediaValue(content.mimetype, len(data), data, content.width, content.height)
