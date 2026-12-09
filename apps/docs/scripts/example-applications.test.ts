import assert from "node:assert/strict";
import { createReadStream, statSync } from "node:fs";
import { createServer } from "node:http";
import type { Server } from "node:http";
import { extname, join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright";
import type { Browser, Page } from "playwright";

import { documentationExamples } from "../example.ts";
import type { DocumentationExampleName } from "../example.ts";

const publicRoot = fileURLToPath(new URL("../public/", import.meta.url));
const contentTypes = new Map([
  [".css", "text/css"],
  [".html", "text/html"],
  [".js", "text/javascript"],
  [".json", "application/json"],
  [".png", "image/png"],
  [".svg", "image/svg+xml"],
  [".woff2", "font/woff2"],
]);

// Each check runs after the application settles on its initial state.
const contentChecks: Record<DocumentationExampleName, (page: Page) => Promise<void>> = {
  market: async (page) => {
    const views = page.locator("#view-buttons button");
    const names = await views.evaluateAll((buttons) =>
      buttons.map((button) => button.dataset.view ?? ""),
    );
    assert.ok(names.length > 0, "The market dashboard offers no saved views.");
    for (const name of names) {
      await page.locator(`#view-buttons button[data-view="${name}"]`).click();
      await settle(page, `saved view ${name}`);
      assert.ok(
        (await page.locator("#performance-chart svg").count()) > 0,
        `Saved view ${name} draws no performance chart.`,
      );
      for (const metric of ["#leader-symbol", "#average-return", "#session-count"]) {
        const value = (await page.locator(metric).textContent())?.trim();
        assert.ok(value && value !== "–", `Saved view ${name} leaves ${metric} empty.`);
      }
      assert.ok(
        (await page.locator("#latest-rows tr").count()) > 0,
        `Saved view ${name} lists no closing prices.`,
      );
    }
  },
  quickstart: async (page) => {
    const states = page.locator("button[data-state]");
    const names = await states.evaluateAll((buttons) =>
      buttons.map((button) => button.dataset.state ?? ""),
    );
    assert.ok(names.length > 0, "The quickstart offers no report windows.");
    for (const name of names) {
      await page.locator(`button[data-state="${name}"]`).click();
      await settle(page, `report window ${name}`);
      const days = (await page.locator("#day-count").textContent())?.trim() ?? "";
      assert.match(days, /^\d+$/, `Report window ${name} shows no recorded day count.`);
      assert.equal(
        (await page.locator("#summary-label").textContent())?.trim(),
        `Last ${days} days`,
        `Report window ${name} shows no recorded summary label.`,
      );
    }
  },
};

let browser: Browser;
let server: Server;
let origin: string;
let problems: Array<string> = [];

const serve = (): Promise<Server> =>
  new Promise((resolveServer) => {
    const created = createServer((request, response) => {
      const { pathname } = new URL(request.url ?? "/", "http://127.0.0.1");
      const path = join(publicRoot, decodeURIComponent(pathname));
      if (!path.startsWith(publicRoot) || !statSync(path, { throwIfNoEntry: false })?.isFile()) {
        response.writeHead(404).end();
        return;
      }
      response.writeHead(200, {
        "content-type": contentTypes.get(extname(path)) ?? "application/octet-stream",
      });
      createReadStream(path).pipe(response);
    });
    created.listen(0, "127.0.0.1", () => resolveServer(created));
  });

const settle = async (page: Page, label: string): Promise<void> => {
  await page.locator('main[aria-busy="false"]').waitFor({ timeout: 30_000 });
  const alerts = await page.getByRole("alert").allTextContents();
  assert.deepEqual(
    [...problems, ...alerts.map((text) => `error state: ${text.replaceAll(/\s+/g, " ").trim()}`)],
    [],
    `The application failed while rendering ${label}.`,
  );
};

before(async () => {
  server = await serve();
  const address = server.address();
  assert.ok(typeof address === "object" && address !== null);
  origin = `http://127.0.0.1:${address.port}`;
  browser = await chromium.launch();
});

after(async () => {
  await browser?.close();
  await new Promise((resolveClose) => {
    server?.close(resolveClose);
  });
});

const isDocumentationExample = (name: string): name is DocumentationExampleName =>
  Object.hasOwn(documentationExamples, name);

for (const name of Object.keys(documentationExamples).filter(isDocumentationExample)) {
  for (const tab of documentationExamples[name].tabs.filter(({ key }) => key === "application")) {
    void test(`${tab.title} renders every recorded state`, { timeout: 120_000 }, async () => {
      problems = [];
      const page = await browser.newPage({ viewport: { height: 900, width: 1280 } });
      page.on("pageerror", (error) => problems.push(`page error: ${error.message}`));
      page.on("console", (message) => {
        if (message.type() === "error") {
          problems.push(`console error: ${message.text().split("\n")[0]}`);
        }
      });
      page.on("requestfailed", (request) => problems.push(`request failed: ${request.url()}`));
      try {
        const response = await page.goto(new URL(tab.href, origin).href);
        assert.equal(response?.status(), 200, `${tab.href} is not published.`);
        await settle(page, "the initial state");
        await contentChecks[name](page);
      } finally {
        await page.close();
      }
    });
  }
}
