import { readdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { test } from "vite-plus/test";
import { openRecording } from "@marimo-team/marimo-export";

// The Python reader tests set this to a directory of recordings. Each verdict
// is written back so both readers judge the same bytes.
const corpus = process.env.MARIMO_EXPORT_RECORDING_CORPUS;
const base = "https://example.test/recording/";

test.runIf(corpus)("records browser reader verdicts for a recording corpus", async () => {
  const names = (await readdir(corpus!)).filter((entry) => entry !== "verdicts.json");
  const verdicts = await Promise.all(
    names.map(async (name) => {
      const directory = pathToFileURL(join(corpus!, name, "/"));
      const fetch: typeof globalThis.fetch = async (request) => {
        const url = typeof request === "object" && "url" in request ? request.url : String(request);
        try {
          return new Response(await readFile(new URL(url.slice(base.length), directory)));
        } catch {
          return new Response(null, { status: 404 });
        }
      };
      try {
        await (await openRecording(base, { fetch })).verify();
        return [name, null] as const;
      } catch (error) {
        return [name, String(error)] as const;
      }
    }),
  );
  await writeFile(join(corpus!, "verdicts.json"), JSON.stringify(Object.fromEntries(verdicts)));
});
