"""Start a Host Protocol v1 server process for `open_host`.

`open_host` chooses a loopback port and an access secret, runs the launcher's
command in the served folder, and connects to the host record that the
process publishes in `hosts-v1/`. Closing the host stops the whole process
tree, including processes that started their own session.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class LaunchCommand:
    """A host process command, its standard input, and the client's editor credential.

    `argv[0]` is resolved on the child's `PATH`. `environment` adds variables
    to the child's environment. `access_token` becomes the client's editor
    credential, when the host serves an editor.
    """

    argv: tuple[str, ...]
    stdin: bytes = b""
    environment: Mapping[str, str] = field(default_factory=dict)
    access_token: str | None = None

    def __post_init__(self) -> None:
        if (
            isinstance(self.argv, str)
            or not self.argv
            or not all(isinstance(arg, str) and arg for arg in self.argv[:1])
            or not all(isinstance(arg, str) for arg in self.argv)
        ):
            raise ValueError("argv must be a nonempty sequence of arguments.")
        if not isinstance(self.stdin, bytes):
            raise TypeError("stdin must be bytes.")


@runtime_checkable
class HostLauncher(Protocol):
    """Build the command that serves a notebook file or folder on a loopback port.

    `secret` is a fresh random credential the launcher can hand to the host,
    for example as its editor access token on standard input.
    """

    @property
    def name(self) -> str: ...

    def command(self, served: Path, *, port: int, secret: str) -> LaunchCommand: ...


class SubprocessLauncher:
    """Run any Host Protocol v1 server from an argument template.

    Each `{notebook}` in an argument becomes the served file or folder,
    each `{folder}` the folder that holds a served file, or the served folder
    itself, and each `{port}` the loopback port to bind. With `pass_secret`,
    the launcher writes the access secret and a newline to standard input
    and gives it to the client as its editor credential.
    """

    name = "subprocess"

    def __init__(
        self,
        argv: Sequence[str],
        *,
        environment: Mapping[str, str] | None = None,
        pass_secret: bool = False,
    ) -> None:
        if isinstance(argv, str) or not argv or not all(isinstance(arg, str) for arg in argv):
            raise ValueError("argv must be a nonempty sequence of argument templates.")
        if not any("{port}" in arg for arg in argv):
            raise ValueError("argv must pass the {port} the host binds.")
        self.argv = tuple(argv)
        self.environment = dict(environment or {})
        self.pass_secret = pass_secret

    def command(self, served: Path, *, port: int, secret: str) -> LaunchCommand:
        values = {
            "{notebook}": str(served),
            "{folder}": str(served if served.is_dir() else served.parent),
            "{port}": str(port),
        }
        pattern = re.compile("|".join(re.escape(placeholder) for placeholder in values))
        return LaunchCommand(
            tuple(pattern.sub(lambda match: values[match[0]], arg) for arg in self.argv),
            stdin=secret.encode("ascii") + b"\n" if self.pass_secret else b"",
            environment=self.environment,
            access_token=secret if self.pass_secret else None,
        )
