"""Own HTTP acquisitions and streamed response bodies for one host connection."""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator, Generator
from contextlib import asynccontextmanager, contextmanager

import anyio
import httpx

from marimo_export._json import JsonObject


class HostError(Exception):
    """A host problem or a failure reading the protocol.

    `status` is the HTTP status of the problem. With `problem`, it is the
    problem's integer `status`.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int | None = None,
        problem: JsonObject | None = None,
    ):
        super().__init__(message)
        stated = None if problem is None else problem.get("status")
        if type(stated) is int:
            if status is not None and status != stated:
                raise ValueError("A host error's status must equal its problem's status.")
            status = stated
        self.code = code
        self.status = status
        self.problem = problem


def closed() -> HostError:
    return HostError("closed", "The host connection is closed.")


class _Body(httpx.AsyncByteStream):
    """Let shutdown interrupt a blocked read, including on an in-process transport."""

    def __init__(self, source: httpx.AsyncByteStream):
        self._source = source
        self._read: anyio.CancelScope | None = None
        self._read_done: anyio.Event | None = None
        self._closing = False
        self._close_done = anyio.Event()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        iterator = self._source.__aiter__()
        while True:
            if self._closing:
                raise closed()
            self._read_done = done = anyio.Event()
            with anyio.CancelScope() as scope:
                self._read = scope
                try:
                    chunk = await anext(iterator)
                except StopAsyncIteration:
                    return
                finally:
                    self._read = None
                    self._read_done = None
                    done.set()
            if scope.cancel_called or self._closing:
                raise closed()
            yield chunk

    async def aclose(self) -> None:
        with anyio.CancelScope(shield=True):
            if self._closing:
                await self._close_done.wait()
                return
            self._closing = True
            try:
                if self._read is not None and self._read_done is not None:
                    self._read.cancel()
                    await self._read_done.wait()
                await self._source.aclose()
            finally:
                self._close_done.set()


class Connection:
    """Close every acquired response and join requests still acquiring their headers."""

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self._pending: dict[anyio.CancelScope, anyio.Event] = {}
        self._bodies: dict[httpx.Response, _Body] = {}
        self._closing = False

    @contextmanager
    def _acquiring(self) -> Generator[None, None, None]:
        if self._closing:
            raise closed()
        done = anyio.Event()
        with anyio.CancelScope() as scope:
            self._pending[scope] = done
            try:
                yield
            finally:
                self._pending.pop(scope)
                done.set()
        if scope.cancel_called or self._closing:
            raise closed()

    @asynccontextmanager
    async def stream(self, request: httpx.Request) -> AsyncGenerator[httpx.Response, None]:
        response = None
        try:
            with self._acquiring():
                response = await self.client.send(request, stream=True)
                if not response.is_closed:
                    assert isinstance(response.stream, httpx.AsyncByteStream)
                    body = _Body(response.stream)
                    response.stream = body
                    self._bodies[response] = body
            assert response is not None
            yield response
        finally:
            if response is not None:
                await self._release(response)

    async def _release(self, response: httpx.Response) -> None:
        with anyio.CancelScope(shield=True):
            body = self._bodies.get(response)
            try:
                await response.aclose()
                # HTTPX marks the response closed before its stream finishes closing.
                if body is not None:
                    await body.aclose()
            finally:
                self._bodies.pop(response, None)

    async def aclose(self) -> None:
        self._closing = True
        pending = tuple(self._pending.items())
        for scope, _ in pending:
            scope.cancel()
        try:
            for _, done in pending:
                await done.wait()
            async with anyio.create_task_group() as group:
                for response in tuple(self._bodies):
                    group.start_soon(self._release, response)
        finally:
            await self.client.aclose()
