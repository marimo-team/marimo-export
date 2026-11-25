from __future__ import annotations

import json
import os
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from marimo_export import ExportSpec, capture
from marimo_export import build as build_notebook_export
from marimo_export._remote.managed import ManagedServer
from marimo_export._remote.sse import SSEParser
from marimo_export.progress import CacheActivity
from marimo_export.repository import ExportRepository
from marimo_export.result import ExportResult
from marimo_export.sessions import Client, Session

# Seconds a managed or borrowed notebook may stay silent before a wait fails.
# Kernel readiness and instantiation report no progress to the wait. Each
# finishes in under a second on a developer machine, and instantiation has
# exceeded 30 s on a loaded CI runner. Timeout tests pass their own short values.
NOTEBOOK_TIMEOUT = 120.0


@contextmanager
def native_session(notebook: Path, *, auto_run: bool = True) -> Iterator[Session]:
    # Opening the editor lets marimo initialize Markdown and executable cells
    # with the same policy it uses when a person opens this notebook.
    with patch.dict(os.environ, {"MARIMO_RUNTIME_AUTO_INSTANTIATE": str(auto_run).lower()}):
        server = ManagedServer(notebook, timeout=NOTEBOOK_TIMEOUT)
    try:
        session_id = uuid4().hex
        request = urllib.request.Request(
            f"{server.base_url}/sse?session_id={session_id}",
            headers={"Authorization": f"Bearer {server.access_token}"},
        )
        with (
            urllib.request.urlopen(request, timeout=NOTEBOOK_TIMEOUT) as stream,
            Client(
                server.base_url, access_token=server.access_token, timeout=NOTEBOOK_TIMEOUT
            ) as client,
        ):
            parser = SSEParser(40 * 1024 * 1024)
            while chunk := stream.read1(65536):
                if any(
                    event.event == "marimo"
                    and json.loads(event.data)["marimo"]["op"] == "completed-run"
                    for event in parser.feed(chunk)
                ):
                    yield client.session(session_id)
                    return
            raise RuntimeError("The editor closed before notebook initialization")
    finally:
        server.stop()


def build(
    notebook: Path,
    *,
    spec: ExportSpec,
    output: Path,
    timeout: float = NOTEBOOK_TIMEOUT,
) -> ExportResult:
    with ExportRepository.open(output.parent / f".{output.name}-repository") as repository:
        return build_notebook_export(
            notebook,
            spec=spec,
            output=output,
            repository=repository,
            timeout=timeout,
        )


def capture_export(
    notebook: Path,
    spec: ExportSpec,
    output: Path,
) -> CacheActivity:
    server = ManagedServer(notebook, timeout=NOTEBOOK_TIMEOUT)
    try:
        server.activate()
        return capture_live(server, spec, output)
    finally:
        server.stop()


def capture_live(
    server: ManagedServer,
    spec: ExportSpec,
    output: Path,
) -> CacheActivity:
    with (
        Client(
            server.base_url, access_token=server.access_token, timeout=NOTEBOOK_TIMEOUT
        ) as client,
        ExportRepository.open(output.parent / f".{output.name}-repository") as repository,
        capture(
            server.base_url,
            session=client.session().id,
            access_token=server.access_token,
            spec=spec,
            repository=repository,
            timeout=NOTEBOOK_TIMEOUT,
        ) as prepared,
    ):
        activity = prepared.cache_activity
        prepared.write(output)
        return activity


def capture_session(
    session: Session,
    spec: ExportSpec,
    output: Path,
) -> CacheActivity:
    with (
        ExportRepository.open(output.parent / f".{output.name}-repository") as repository,
        session.capture(spec=spec, repository=repository) as prepared,
    ):
        activity = prepared.cache_activity
        prepared.write(output)
        return activity


__all__ = [
    "NOTEBOOK_TIMEOUT",
    "build",
    "capture_export",
    "capture_live",
    "capture_session",
    "native_session",
]
