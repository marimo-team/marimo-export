import { Effect, Schema, Stream } from "effect";
import { ChildProcess, ChildProcessSpawner } from "effect/process";

class CommandError extends Schema.TaggedError<CommandError>()("CommandError", {
  command: Schema.String,
  args: Schema.Array(Schema.String),
  exitCode: Schema.Number,
  stderr: Schema.String,
}) {
  override get message(): string {
    const detail = this.stderr.trim();
    return `${[this.command, ...this.args].join(" ")} exited with status ${this.exitCode}${detail ? `\n${detail}` : ""}`;
  }
}

interface RunOptions {
  readonly cwd?: string;
  readonly env?: Record<string, string>;
}

const text = <E>(stream: Stream.Stream<Uint8Array, E>) =>
  stream.pipe(Stream.decodeText(), Stream.mkString);

/** Runs a command with the parent's terminal output and fails on a nonzero exit. */
export const run = Effect.fn("run")(function* (
  command: string,
  args: ReadonlyArray<string>,
  options: RunOptions = {},
) {
  const spawner = yield* ChildProcessSpawner.ChildProcessSpawner;
  const exitCode = yield* spawner.exitCode(
    ChildProcess.make(command, args, {
      ...options,
      extendEnv: true,
      stdin: "ignore",
      stdout: "inherit",
      stderr: "inherit",
    }),
  );
  if (exitCode !== 0) {
    return yield* new CommandError({ command, args, exitCode, stderr: "" });
  }
});

/** Runs a command and returns its trimmed standard output. */
export const capture = Effect.fn("capture")(function* (
  command: string,
  args: ReadonlyArray<string>,
  options: RunOptions = {},
) {
  const spawner = yield* ChildProcessSpawner.ChildProcessSpawner;
  const child = yield* spawner.spawn(
    ChildProcess.make(command, args, { ...options, extendEnv: true, stdin: "ignore" }),
  );
  const [stdout, stderr, exitCode] = yield* Effect.all(
    [text(child.stdout), text(child.stderr), child.exitCode],
    { concurrency: "unbounded" },
  );
  if (exitCode !== 0) {
    return yield* new CommandError({ command, args, exitCode, stderr });
  }
  return stdout.trim();
}, Effect.scoped);
