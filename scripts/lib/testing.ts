import { Effect, Layer, Sink, Stream } from "effect";
import { ChildProcess, ChildProcessSpawner } from "effect/process";

export interface Invocation {
  readonly command: string;
  readonly args: ReadonlyArray<string>;
  readonly cwd: string | undefined;
}

export interface Reply {
  readonly exitCode?: number;
  readonly stdout?: string;
}

const encode = (text: string | undefined) =>
  text === undefined ? Stream.empty : Stream.make(new TextEncoder().encode(text));

/** A `ChildProcessSpawner` that answers every command from `respond` and starts no process. */
export const commands = (respond: (invocation: Invocation) => Reply | void) =>
  Layer.succeed(
    ChildProcessSpawner.ChildProcessSpawner,
    ChildProcessSpawner.make((command) =>
      Effect.sync(() => {
        if (!ChildProcess.isStandardCommand(command)) {
          throw new Error("Expected a single command");
        }
        const reply =
          respond({
            command: command.command,
            args: command.args.map(String),
            cwd: command.options.cwd,
          }) ?? {};
        const exitCode = ChildProcessSpawner.ExitCode(reply.exitCode ?? 0);
        return ChildProcessSpawner.makeHandle({
          pid: ChildProcessSpawner.ProcessId(1),
          exitCode: Effect.succeed(exitCode),
          exitStatus: Effect.succeed({ _tag: "Exited", code: exitCode }),
          isRunning: Effect.succeed(false),
          kill: () => Effect.void,
          unref: Effect.succeed(Effect.void),
          stdin: Sink.drain,
          stdout: encode(reply.stdout),
          stderr: Stream.empty,
          all: encode(reply.stdout),
          getInputFd: () => Sink.drain,
          getOutputFd: () => Stream.empty,
        });
      }),
    ),
  );
