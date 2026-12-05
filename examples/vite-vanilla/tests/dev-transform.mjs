import assert from "node:assert/strict";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { createServer } from "vite-plus";

const root = fileURLToPath(new URL("../", import.meta.url));

export const verifyDevelopmentTransform = async () => {
  const server = await createServer({
    root,
    logLevel: "silent",
    optimizeDeps: { noDiscovery: true, include: [] },
  });

  try {
    const importer = fileURLToPath(new URL("../src/main.ts", import.meta.url));
    const reader = await server.pluginContainer.resolveId(
      "@marimo-team/marimo-export/recording",
      importer,
    );
    assert.ok(reader);
    assert.ok(await server.transformRequest(`/@fs/${reader.id}`));
    assert.ok(await server.transformRequest("/src/main.ts"));
  } finally {
    await server.close();
  }
};

if (process.argv[1] !== undefined && fileURLToPath(import.meta.url) === resolve(process.argv[1])) {
  await verifyDevelopmentTransform();
  process.exit(0);
}
