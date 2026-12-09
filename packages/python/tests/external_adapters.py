"""A Studio-style host adapter built only on the public `marimo_export.host` SPI.

A Studio-style host serves three operations beside Host Protocol v1:

| Operation               | Route                                                   |
| ----------------------- | ------------------------------------------------------- |
| `studio.variable.read`  | `GET notebooks/{id}/studio/variables/{variable}/value`  |
|                         | `GET notebooks/{id}/studio/media/{media_id}`            |
| `studio.widget.read`    | `GET notebooks/{id}/runtime/studio/widgets`             |
| `studio.widget.send`    | `POST notebooks/{id}/runtime/studio/widgets/send`       |

The adapter binds a driver for each operation the notebook permits, and a
denied driver for each one the host offers and the notebook does not permit,
so a denied operation never falls back to marimo's native mechanisms.
"""

from __future__ import annotations

import base64
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any
from urllib.parse import quote

import anyio
from marimo_export.host import (
    HostClient,
    HostError,
    MediaHandle,
    Revision,
    ValueMedia,
    ValueRead,
    WidgetState,
)
from marimo_export.host.experimental import (
    AdapterContext,
    DeniedDriver,
    HostDrivers,
    MarimoWidgetDriver,
    check_reads,
    deny_operation,
    validate_widget_request,
)
from marimo_export.values import ReadSpec, Rules, Size, Transform, is_text

VALUE_READ = "studio.variable.read"
WIDGET_READ = "studio.widget.read"
WIDGET_SEND = "studio.widget.send"
STUDIO_OPERATIONS = (VALUE_READ, WIDGET_READ, WIDGET_SEND)
# These statuses reject a request before it reaches the runtime.
_REFUSED = frozenset({400, 401, 403, 404, 409, 422, 501})


def _segment(value: str) -> str:
    return quote(value, safe="")


def _revision(row: dict[str, Any]) -> Revision:
    revision = row.get("revision")
    if (
        not isinstance(revision, dict)
        or not isinstance(revision.get("execution_id"), str)
        or type(revision.get("update")) is not int
    ):
        raise HostError("invalid-response", "The host returned an invalid revision.")
    return Revision(revision["execution_id"], revision["update"])


def _dimensions(metadata: dict[str, Any]) -> tuple[int | None, int | None]:
    width, height = metadata.get("width"), metadata.get("height")
    return (
        width if type(width) is int else None,
        height if type(height) is int else None,
    )


def _inline(media: dict[str, Any], max_bytes: int, width: int | None, height: int | None):
    mimetype, data = media.get("mimetype"), media.get("data")
    if not isinstance(mimetype, str) or not isinstance(data, str):
        raise HostError("invalid-response", "The host returned invalid media.")
    if is_text(mimetype):
        size = len(data.encode())
    else:
        prefix = f"data:{mimetype};base64,"
        encoded = data.removeprefix(prefix)
        if len(encoded) > ((max_bytes + 2) // 3) * 4:
            raise HostError("too-large", "The host media exceeds the read limit.")
        size = len(base64.b64decode(encoded, validate=True))
    if size > max_bytes:
        raise HostError("too-large", "The host media exceeds the read limit.")
    return ValueMedia(mimetype, data, width, height)


class StudioValueReader:
    """Read variables through a Studio-style host's value and media routes."""

    def __init__(self, client: HostClient) -> None:
        self.client = client

    def check(self, reads: Mapping[str, ReadSpec], rules: Sequence[Rules]) -> None:
        check_reads(reads, rules, features=("pointer",))

    async def read(
        self,
        notebook_id: str,
        variable_id: str,
        *,
        variable_name: str | None = None,
        revision: Revision | None = None,
        pointer: str = "",
        transform: Transform | None = None,
        accept: Iterable[str] = (),
        size: Size | None = None,
        rules: Sequence[Rules] = (),
        max_bytes: int = 64 * 1024 * 1024,
    ) -> ValueRead:
        if size is not None:
            raise HostError(
                "unsupported-operation", "The host value route does not accept a drawing size."
            )
        accepted = tuple(accept)
        params = {}
        if pointer:
            params["pointer"] = pointer
        if accepted:
            params["accept"] = ",".join(accepted)
        row = await self.client.request(
            "GET",
            f"notebooks/{_segment(notebook_id)}/studio/variables/{_segment(variable_id)}/value",
            params=params,
            max_bytes=max_bytes * 2 + 65536,
        )
        if row.get("variable_id") != variable_id:
            raise HostError("invalid-response", "The host returned another variable.")
        content = row.get("value")
        if not isinstance(content, dict):
            raise HostError("invalid-response", "The host returned an invalid variable value.")
        metadata = content.get("metadata", {})
        if not isinstance(metadata, dict):
            raise HostError("invalid-response", "The host returned invalid media metadata.")
        width, height = _dimensions(metadata)
        value: ValueMedia | MediaHandle
        if content.get("kind") == "media" and isinstance(content.get("media"), dict):
            value = _inline(content["media"], max_bytes, width, height)
        elif content.get("kind") == "handle":
            length, handle, mimetype = (
                content.get("size"),
                content.get("media_id"),
                content.get("mimetype"),
            )
            if (
                type(length) is not int
                or length < 0
                or not isinstance(handle, str)
                or not handle
                or not isinstance(mimetype, str)
            ):
                raise HostError("invalid-response", "The host returned an invalid media handle.")
            if length > max_bytes:
                raise HostError("too-large", "The media handle exceeds the read limit.")
            value = MediaHandle(handle, mimetype, length, width, height)
        else:
            raise HostError("invalid-response", "The host returned an unknown value kind.")
        if accepted and "*/*" not in accepted and value.mimetype not in accepted:
            raise HostError("invalid-response", "The host returned an unrequested media type.")
        # The route answers data for a listed type and display media otherwise.
        answered = value.mimetype if value.mimetype in accepted else "*/*"
        read = ValueRead(variable_id, _revision(row), value, answered)
        if revision is not None and read.revision != revision:
            raise HostError("conflict", "The variable changed before the read.")
        return read

    async def read_media(
        self, notebook_id: str, handle: MediaHandle, *, max_bytes: int = 64 * 1024 * 1024
    ) -> bytes:
        if not isinstance(handle, MediaHandle) or type(handle.size) is not int or handle.size < 0:
            raise ValueError("The media handle must declare a bounded byte length.")
        if handle.size > max_bytes:
            raise HostError("too-large", "The media handle exceeds the read limit.")
        path = f"notebooks/{_segment(notebook_id)}/studio/media/{_segment(handle.media_id)}"
        async with self.client.response("GET", path) as response:
            mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if mime != handle.mimetype:
                raise HostError("invalid-response", "The media type disagrees with the handle.")
            data = bytearray()
            async for part in response.aiter_bytes():
                if len(data) + len(part) > handle.size:
                    raise HostError("invalid-response", "The media exceeds its declared size.")
                data.extend(part)
        if len(data) != handle.size:
            raise HostError("invalid-response", "The media ended before its declared size.")
        return bytes(data)


class StudioWidgetChannel:
    """Read and send widget requests through a Studio-style host's widget routes."""

    def __init__(self, client: HostClient, *, send: bool) -> None:
        self.client = client
        self._send = send

    async def read(self, notebook_id: str) -> WidgetState:
        try:
            with anyio.fail_after(self.client.timeout):
                row = await self.client.request(
                    "GET", f"notebooks/{_segment(notebook_id)}/runtime/studio/widgets"
                )
        except TimeoutError as error:
            raise HostError("timeout", "Timed out reading the notebook's widgets.") from error
        return WidgetState.from_record(row)

    async def send(
        self,
        notebook_id: str,
        request: dict[str, Any],
        *,
        key: str,
        runtime_id: str | None = None,
        submitted: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        if not self._send:
            deny_operation(WIDGET_SEND)
        validate_widget_request(request)
        try:
            answer = await self.client.request(
                "POST",
                f"notebooks/{_segment(notebook_id)}/runtime/studio/widgets/send",
                body=request,
                key=key,
            )
        except HostError as error:
            if error.status not in _REFUSED and submitted is not None:
                submitted()
            raise
        except BaseException:
            if submitted is not None:
                submitted()
            raise
        if submitted is not None:
            submitted()
        return answer


class StudioStyleAdapter:
    """Bind a Studio-style host's widget and value routes above marimo's adapter."""

    name = "studio-style"

    def __init__(self, priority: int = 10) -> None:
        self.priority = priority

    def bind(self, context: AdapterContext) -> HostDrivers:
        client = context.client
        offered, permitted = context.capabilities.offered, context.capabilities.permitted
        values: StudioValueReader | DeniedDriver | None = None
        if VALUE_READ in permitted:
            values = StudioValueReader(client)
        elif VALUE_READ in offered:
            values = DeniedDriver(VALUE_READ)
        inputs: MarimoWidgetDriver | DeniedDriver | None = None
        if WIDGET_READ in permitted:
            channel = StudioWidgetChannel(client, send=WIDGET_SEND in permitted)
            inputs = MarimoWidgetDriver(context, channel)
        elif WIDGET_READ in offered:
            inputs = DeniedDriver(WIDGET_READ)
        return HostDrivers(inputs=inputs, values=values)
