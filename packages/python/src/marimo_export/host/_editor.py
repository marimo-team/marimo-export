"""Read and update notebook widgets over an authenticated editor kiosk session."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

import msgspec

from marimo_export._json import JsonObject, json_object

from ._client import HostError, frames

if TYPE_CHECKING:
    from ._client import HostClient, HostEvent

_TOKEN = re.compile(rb'<marimo-server-token\b[^>]*\bdata-token="([^"]+)"')
_REPLAY_LIMIT = 64 * 1024 * 1024


class EditorWidgets:
    def __init__(self, host: HostClient) -> None:
        self.host = host
        self._skew: str | None = None

    @asynccontextmanager
    async def _open(
        self, notebook_id: str, runtime_id: str | None
    ) -> AsyncIterator[tuple[str, JsonObject, JsonObject, AsyncIterator[HostEvent]]]:
        catalog = await self.host.snapshot(kinds=("project", "notebook"))
        roots = {
            project["id"]: project["root"]
            for event in catalog
            if event.kind == "project"
            and isinstance(project := event.data["project"], dict)
            and isinstance(project.get("id"), str)
            and isinstance(project.get("root"), str)
        }
        path = None
        for event in catalog:
            if event.kind != "notebook":
                continue
            notebook = json_object(event.data["notebook"])
            if notebook["id"] == notebook_id and isinstance(notebook.get("project_id"), str):
                root = roots.get(str(notebook["project_id"]))
                if isinstance(root, str) and isinstance(notebook["path"], str):
                    path = str(Path(root) / notebook["path"])
                break
        if path is None:
            raise HostError("not-found", "The editor requires a file-backed notebook.")
        session_id = uuid4().hex
        params = {
            "session_id": session_id,
            "file": path,
            "kiosk": "true",
            "kinds": "attachment,runtime,marimo",
        }
        async with self.host.response(
            "GET", "/sse", params=params, editor=True, headers={"Accept": "text/event-stream"}
        ) as response:
            if response.headers.get("content-type", "").split(";")[0] != "text/event-stream":
                raise HostError("invalid-response", "Expected an editor event stream.")
            events = frames(response)
            runtime: JsonObject = {}
            async for event in events:
                if event.kind == "close":
                    raise HostError("no-runtime", "The editor closed the widget session.")
                if event.kind == "runtime":
                    runtime = json_object(event.data["runtime"])
                elif event.kind == "marimo":
                    ready = json_object(event.data["marimo"])
                    if ready["op"] == "kernel-ready":
                        if json_object(runtime.get("state")).get("status") != "ready":
                            raise HostError("no-runtime", "The notebook runtime is unavailable.")
                        if runtime_id is not None and runtime["id"] != runtime_id:
                            raise HostError("runtime-changed", "The notebook runtime changed.")
                        yield session_id, runtime, ready, events
                        return
            raise HostError("no-runtime", "The editor session ended before the kernel was ready.")

    async def read(self, notebook_id: str) -> JsonObject:
        async with self._open(notebook_id, None) as (_, runtime, ready, events):
            # The host announces our distinct attachment after the kiosk's
            # initial replay. This marks its end even when there are no models.
            marker = self.host.new_key()
            async with self.host.events(
                notebook_id, kinds=("runtime",), headers={"Marimo-Attachment-Identity": marker}
            ) as attachment:
                async for event in attachment:
                    if event.kind == "ready":
                        break
                else:
                    raise HostError("invalid-response", "The host attachment failed to open.")
            models: dict[str, JsonObject] = {}
            size = 0
            async for event in events:
                if event.kind == "attachment":
                    if json_object(event.data["attachment"]).get("identity") == marker:
                        return {
                            "runtime_id": runtime["id"],
                            "values": json_object(ready.get("ui_values") or {}),
                            "models": list(models.values()),
                        }
                elif event.kind == "marimo":
                    notice = json_object(event.data["marimo"])
                    if notice["op"] != "model-lifecycle":
                        continue
                    model_id = notice["model_id"]
                    if not isinstance(model_id, str):
                        raise HostError("invalid-response", "Invalid widget model id.")
                    method = json_object(notice["message"]).get("method")
                    if method == "open":
                        size += len(msgspec.json.encode(notice))
                        if size > _REPLAY_LIMIT:
                            raise HostError("too-large", "The widget model replay is too large.")
                        models[model_id] = notice
                    elif method == "close":
                        models.pop(model_id, None)
                elif event.kind == "runtime.removed" or event.kind == "close":
                    break
                elif event.kind == "runtime":
                    current = json_object(event.data["runtime"])
                    if (
                        current["id"] != runtime["id"]
                        or json_object(current["state"]).get("status") != "ready"
                    ):
                        break
            raise HostError("runtime-changed", "The widget replay ended before its attachment.")

    async def send(
        self, notebook_id: str, request: JsonObject, key: str, runtime_id: str | None
    ) -> JsonObject:
        path, body = _call(request, key)
        async with self._open(notebook_id, runtime_id) as (session_id, runtime, _, _events):
            headers = {"Marimo-Session-Id": session_id}
            if self._skew is not None:
                headers["Marimo-Server-Token"] = self._skew
            try:
                await self.host.request("POST", path, body=body, headers=headers, editor=True)
            except HostError as error:
                if error.status != 401:
                    raise
                # Skew-protected editors reject the write before enqueueing
                # it. Fetch the page token and submit the authorized request.
                async with self.host.response("GET", "/", editor=True) as page:
                    content = bytearray()
                    async for chunk in page.aiter_bytes():
                        if len(content) + len(chunk) > 4 * 1024 * 1024:
                            raise HostError(
                                "too-large", "The editor page exceeds its size limit."
                            ) from error
                        content.extend(chunk)
                token = _TOKEN.search(content)
                if token is None:
                    raise HostError(
                        "unsupported-operation", "The editor page supplied no skew token."
                    ) from error
                self._skew = token.group(1).decode("ascii")
                headers["Marimo-Server-Token"] = self._skew
                await self.host.request("POST", path, body=body, headers=headers, editor=True)
            return runtime


def _call(request: JsonObject, key: str) -> tuple[str, JsonObject]:
    kind = request["kind"]
    if kind == "set_values":
        values = json_object(request["values"])
        return "/api/kernel/set_ui_element_value", {
            "objectIds": list(values),
            "values": list(values.values()),
        }
    if kind == "invoke":
        return "/api/kernel/function_call", {
            "functionCallId": key,
            "namespace": request["namespace"],
            "functionName": request["name"],
            "args": request["args"],
        }
    message = json_object(request["message"])
    sent: JsonObject
    if message["kind"] == "update":
        sent = {
            "method": "update",
            "state": message["state"],
            "bufferPaths": message["buffer_paths"],
        }
    else:
        sent = {"method": "custom", "content": message["content"]}
    return "/api/kernel/set_model_value", {
        "modelId": request["model_id"],
        "message": sent,
        "buffers": request["buffers"],
    }
