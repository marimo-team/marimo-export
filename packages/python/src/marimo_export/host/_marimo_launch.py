"""Launch `marimo edit` as an owned Host Protocol v1 server."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from .launchers import LaunchCommand

_MANAGED_OPTIONS = frozenset(
    {
        "--",
        "--host",
        "--port",
        "-p",
        "--token-password",
        "--token-password-file",
        "--no-token",
    }
)


class MarimoLauncher:
    """Serve a notebook with `marimo edit` on loopback, with an editor access token.

    `command` is the executable and leading arguments that start marimo.
    `arguments` follow the notebook path on the `marimo edit` command.
    `cache_cells` overrides marimo's automatic cell cache setting; None keeps
    marimo's configuration.
    """

    name = "marimo"

    def __init__(
        self,
        command: Sequence[str] = ("marimo",),
        *,
        arguments: Sequence[str] = (),
        cache_cells: bool | None = None,
    ) -> None:
        if (
            isinstance(command, str)
            or not command
            or not all(isinstance(arg, str) and arg for arg in command)
        ):
            raise ValueError("command must be a nonempty sequence of executable arguments.")
        if isinstance(arguments, str) or not all(isinstance(arg, str) for arg in arguments):
            raise TypeError("arguments must be a sequence of edit arguments.")
        if any(arg.partition("=")[0] in _MANAGED_OPTIONS for arg in arguments):
            raise ValueError("The launcher manages the edit host, port, and access token.")
        if cache_cells is not None and not isinstance(cache_cells, bool):
            raise TypeError("cache_cells must be a boolean or None.")
        self.command_prefix = tuple(command)
        self.arguments = tuple(arguments)
        self.cache_cells = cache_cells

    def command(self, served: Path, *, port: int, secret: str) -> LaunchCommand:
        cache_options = (
            ()
            if self.cache_cells is None
            else ("--config", f"runtime.cache_cells={str(self.cache_cells).lower()}")
        )
        return LaunchCommand(
            (
                *self.command_prefix,
                "edit",
                str(served),
                "--headless",
                "--skip-update-check",
                *self.arguments,
                *cache_options,
                "--host",
                "127.0.0.1",
                "--token",
                "--token-password-file",
                "-",
                "--port",
                str(port),
            ),
            stdin=secret.encode("ascii") + b"\n",
            # marimo stops when the recorder that owns it exits.
            environment={"MARIMO_ANCESTOR_PID": str(os.getpid())},
            access_token=secret,
        )
