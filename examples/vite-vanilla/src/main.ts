import { openRecording } from "@marimo-team/marimo-export";
import type { Recording, State } from "@marimo-team/marimo-export";
import { tableFromIPC } from "@uwdata/flechette";
import embed from "vega-embed";
import type { VisualizationSpec } from "vega-embed";
import { parseMarketSummary } from "./market-summary";
import type { MarketSummary } from "./market-summary";
import { showQuotes } from "./quote-detail";
import "./quote-detail.css";
import "./style.css";

interface ViewCopy {
  readonly button: string;
  readonly cadence: string;
  readonly description: string;
  readonly title: string;
}

interface PriceRow {
  readonly "Close Change": number;
  readonly Close: number;
  readonly Date: Date;
  readonly High: number;
  readonly Low: number;
  readonly Symbol: string;
}

interface DecodedPriceRow {
  readonly "Close Change"?: unknown;
  readonly Close?: unknown;
  readonly Date?: unknown;
  readonly High?: unknown;
  readonly Low?: unknown;
  readonly Symbol?: unknown;
}

const views = new Map<string, ViewCopy>([
  [
    "baseline",
    {
      button: "Leaders",
      cadence: "Daily close",
      description: "Apple, Microsoft, and Alphabet",
      title: "Market leaders",
    },
  ],
  [
    "cloud_platforms",
    {
      button: "Cloud",
      cadence: "Daily close",
      description: "Microsoft, Alphabet, and Amazon",
      title: "Cloud platforms",
    },
  ],
  [
    "ai_buildout",
    {
      button: "AI buildout",
      cadence: "Daily close",
      description: "CoreWeave alongside Microsoft and Alphabet",
      title: "AI infrastructure",
    },
  ],
  [
    "full_watchlist",
    {
      button: "All names",
      cadence: "Daily close",
      description: "The complete five-company watchlist",
      title: "Full watchlist",
    },
  ],
  [
    "weekly_view",
    {
      button: "Weekly",
      cadence: "Weekly close",
      description: "The full watchlist with weekly movement",
      title: "Weekly pulse",
    },
  ],
]);

const companyNames = new Map([
  ["AAPL", "Apple"],
  ["AMZN", "Amazon"],
  ["CRWV", "CoreWeave"],
  ["GOOGL", "Alphabet"],
  ["MSFT", "Microsoft"],
]);

const dashboard = required<HTMLElement>("#dashboard");
const viewButtons = required<HTMLElement>("#view-buttons");
const status = required<HTMLElement>("#status");
const errorPanel = required<HTMLElement>("#error-panel");
const errorMessage = required<HTMLElement>("#error-message");
const viewWindow = required<HTMLElement>("#view-window");
const viewTitle = required<HTMLElement>("#view-title");
const viewDescription = required<HTMLElement>("#view-description");
const leaderSymbol = required<HTMLElement>("#leader-symbol");
const leaderReturn = required<HTMLElement>("#leader-return");
const averageReturn = required<HTMLElement>("#average-return");
const sessionCount = required<HTMLElement>("#session-count");
const latestDate = required<HTMLElement>("#latest-date");
const latestSummary = required<HTMLElement>("#latest-summary");
const latestRows = required<HTMLElement>("#latest-rows");
const changePeriod = required<HTMLElement>("#change-period");
let chartHost = required<HTMLElement>("#performance-chart");
let explorerHost = required<HTMLElement>("#market-explorer");
let snapshotHost = required<HTMLElement>("#performance-snapshot");

let recording: Recording;
let active: AbortController | undefined;
let release: (() => void) | undefined;

await start();

async function start(): Promise<void> {
  try {
    recording = await openRecording("./recording/");
    const states = new Set(recording.states.flatMap((entry) => entry.names));
    viewButtons.replaceChildren(
      ...[...views.entries()].flatMap(([name, copy]) => {
        if (!states.has(name)) {
          return [];
        }
        const button = document.createElement("button");
        button.type = "button";
        button.dataset.view = name;
        button.textContent = copy.button;
        button.addEventListener("click", () => requestView(name));
        return [button];
      }),
    );
    const name = new URL(location.href).searchParams.get("view") ?? recording.defaultState;
    requestView(states.has(name) && views.has(name) ? name : recording.defaultState);
  } catch (error) {
    showError(error);
  }
}

function requestView(name: string): void {
  const copy = views.get(name);
  if (copy === undefined) {
    return;
  }
  active?.abort();
  const controller = new AbortController();
  active = controller;
  setBusy(name, true);
  void renderView(name, copy, controller.signal).catch((error: unknown) => {
    if (!controller.signal.aborted) {
      showError(error);
    }
  });
}

function read(state: State, name: string, mimetype: string, signal: AbortSignal) {
  return state.read(name, { accept: [mimetype], signal });
}

async function renderView(alias: string, copy: ViewCopy, signal: AbortSignal): Promise<void> {
  const state = await recording.state(alias, { signal });
  const [table, metrics, chart, snapshot] = await Promise.all([
    read(state, "price_history", "application/vnd.apache.arrow.stream", signal),
    read(state, "market_summary", "application/json", signal),
    read(state, "performance_chart", "application/json", signal),
    read(state, "performance_snapshot", "image/png", signal),
  ]);
  signal.throwIfAborted();
  const rows = parseRows(table.bytes);
  const summary = parseMarketSummary(metrics.json());
  assertMarketRows(rows, summary);
  const chartWidth = () => Math.max(180, Math.floor(chartHost.clientWidth) - 58);
  let previousWidth = chartWidth();
  const spec: VisualizationSpec = {
    // Vega-Embed tags each data row, and json() returns frozen values.
    ...parseChartSpec(structuredClone(chart.json())),
    height: previousWidth < 500 ? 215 : 340,
    width: previousWidth,
  };
  const nextChart = stagingHost(chartHost);
  const nextExplorer = stagingHost(explorerHost);
  const nextSnapshot = stagingHost(snapshotHost);
  showQuotes(nextExplorer, rows);
  const image = new Image();
  image.alt = `Relative performance for ${copy.title}`;
  const url = URL.createObjectURL(
    new Blob([new Uint8Array(snapshot.bytes)], { type: "image/png" }),
  );
  image.src = url;
  nextSnapshot.append(image);
  let drawn: Awaited<ReturnType<typeof embed>> | undefined;
  const observer = new ResizeObserver(() => {
    const width = chartWidth();
    if (drawn && width !== previousWidth) {
      previousWidth = width;
      drawn.view
        .width(width)
        .height(width < 500 ? 215 : 340)
        .run();
    }
  });
  const dispose = () => {
    observer.disconnect();
    drawn?.finalize();
    URL.revokeObjectURL(url);
  };
  try {
    drawn = await embed(nextChart, spec, { actions: false, renderer: "svg" });
    await image.decode();
    signal.throwIfAborted();
    for (const [previous, next] of [
      [chartHost, nextChart],
      [explorerHost, nextExplorer],
      [snapshotHost, nextSnapshot],
    ] as const) {
      next.id = previous.id;
      previous.replaceWith(next);
    }
    chartHost = nextChart;
    explorerHost = nextExplorer;
    snapshotHost = nextSnapshot;
    release?.();
    release = dispose;
    observer.observe(nextChart);
    const locationUrl = new URL(location.href);
    locationUrl.searchParams.set("view", alias);
    history.replaceState(history.state, "", locationUrl);
    renderMarketView(rows, summary, copy);
    setBusy(alias, false);
    errorPanel.hidden = true;
  } catch (error) {
    dispose();
    throw error;
  }
}

function stagingHost(host: HTMLElement): HTMLElement {
  const staged = host.cloneNode(false);
  if (!(staged instanceof HTMLElement)) {
    throw new Error("The staging host must be an element.");
  }
  staged.removeAttribute("id");
  return staged;
}

function assertMarketRows(rows: ReadonlyArray<PriceRow>, summary: MarketSummary): void {
  const series = groupBySymbol(rows);
  for (const item of summary.periodReturns) {
    if (series.get(item.symbol)?.at(-1) === undefined) {
      throw new Error(`${item.symbol} has no exported prices.`);
    }
  }
}

function renderMarketView(
  rows: ReadonlyArray<PriceRow>,
  summary: MarketSummary,
  copy: ViewCopy,
): void {
  const series = groupBySymbol(rows);
  const returns = summary.periodReturns.map(({ return: periodReturn, symbol }) => {
    const latest = series.get(symbol)?.at(-1);
    if (latest === undefined) {
      throw new Error(`${symbol} has no exported prices.`);
    }
    return { latest, return: periodReturn, symbol };
  });

  viewWindow.textContent = `${formatDate(summary.firstSession, "short")} to ${formatDate(
    summary.lastSession,
    "long",
  )} · ${copy.cadence}`;
  viewTitle.textContent = copy.title;
  viewDescription.textContent = copy.description;
  leaderSymbol.textContent = summary.leader.symbol;
  leaderReturn.textContent = formatPercent(summary.leader.return);
  averageReturn.textContent = formatPercent(summary.averageReturn);
  sessionCount.textContent = String(summary.sessionCount);
  latestDate.textContent = formatDate(summary.lastSession, "short");
  latestSummary.textContent = `${summary.companyCount} companies · ${summary.observationCount} observations`;
  changePeriod.textContent = copy.cadence === "Weekly close" ? "Week" : "Day";
  latestRows.replaceChildren(
    ...returns
      .sort((left, right) => right.return - left.return)
      .map(({ latest, return: periodReturn }) => marketRow(latest, periodReturn, summary.currency)),
  );
}

function marketRow(row: PriceRow, periodReturn: number, currency: string): HTMLTableRowElement {
  const result = document.createElement("tr");
  result.dataset.symbol = row.Symbol;
  const company = document.createElement("td");
  const name = document.createElement("strong");
  const ticker = document.createElement("span");
  name.textContent = companyNames.get(row.Symbol) ?? row.Symbol;
  ticker.textContent = row.Symbol;
  company.append(name, ticker);
  result.append(
    company,
    cell(formatCurrency(row.Close, currency), "numeric"),
    cell(formatPercent(row["Close Change"]), percentClass(row["Close Change"])),
    cell(formatPercent(periodReturn), percentClass(periodReturn)),
    cell(
      `${formatCurrency(row.Low, currency)} to ${formatCurrency(row.High, currency)}`,
      "numeric",
    ),
  );
  return result;
}

function parseRows(bytes: Uint8Array): ReadonlyArray<PriceRow> {
  const values: ReadonlyArray<DecodedPriceRow> = tableFromIPC(bytes, { useDate: true }).toArray();
  const rows = values.map((value) => {
    if (!(value.Date instanceof Date) || !Number.isFinite(value.Date.valueOf())) {
      throw new Error("The price table needs a trading date.");
    }
    return {
      "Close Change":
        value["Close Change"] === null || value["Close Change"] === undefined
          ? Number.NaN
          : requiredNumber(value["Close Change"], "Close Change"),
      Close: requiredNumber(value.Close, "Close"),
      Date: value.Date,
      High: requiredNumber(value.High, "High"),
      Low: requiredNumber(value.Low, "Low"),
      Symbol: String(value.Symbol),
    };
  });
  if (rows.length === 0) {
    throw new Error("The selected market view has no prices.");
  }
  return rows;
}

function groupBySymbol(
  rows: ReadonlyArray<PriceRow>,
): ReadonlyMap<string, ReadonlyArray<PriceRow>> {
  const grouped = new Map<string, Array<PriceRow>>();
  for (const row of rows) {
    const values = grouped.get(row.Symbol) ?? [];
    values.push(row);
    grouped.set(row.Symbol, values);
  }
  for (const values of grouped.values()) {
    values.sort((left, right) => left.Date.getTime() - right.Date.getTime());
  }
  if (grouped.size === 0) {
    throw new Error("The selected market view has no companies.");
  }
  return grouped;
}

function setBusy(name: string, busy: boolean): void {
  const title = views.get(name)?.title;
  if (title === undefined) {
    throw new Error(`Unknown market view ${JSON.stringify(name)}.`);
  }
  dashboard.setAttribute("aria-busy", String(busy));
  dashboard.dataset.loading = String(busy);
  for (const button of viewButtons.querySelectorAll<HTMLButtonElement>("button")) {
    const selected = button.dataset.view === name;
    button.dataset.active = String(selected);
    button.setAttribute("aria-pressed", String(selected));
  }
  status.textContent = busy ? `Loading ${title}` : `${title} ready`;
}

function showError(cause: unknown): void {
  console.error(cause);
  dashboard.setAttribute("aria-busy", "false");
  dashboard.dataset.loading = "false";
  errorPanel.hidden = false;
  errorMessage.textContent = "Reload the page to try again.";
  status.textContent = "Market data could not be opened";
}

function cell(value: string, className: string): HTMLTableCellElement {
  const result = document.createElement("td");
  result.className = className;
  result.textContent = value;
  return result;
}

function percentClass(value: number): string {
  return value >= 0 ? "numeric positive" : "numeric negative";
}

function formatPercent(value: number): string {
  if (!Number.isFinite(value)) {
    return "n/a";
  }
  return `${value >= 0 ? "+" : ""}${(value * 100).toFixed(1)}%`;
}

function formatCurrency(value: number, currency: string): string {
  return new Intl.NumberFormat("en-US", {
    currency,
    maximumFractionDigits: 2,
    style: "currency",
  }).format(value);
}

function formatDate(value: number, length: "short" | "long"): string {
  return new Intl.DateTimeFormat("en-US", {
    day: "numeric",
    month: "short",
    year: length === "long" ? "numeric" : undefined,
  }).format(value);
}

function requiredNumber(value: unknown, name: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new Error(`${name} must be numeric.`);
  }
  return value;
}

function parseChartSpec(spec: unknown): VisualizationSpec {
  if (typeof spec !== "object" || spec === null || Array.isArray(spec)) {
    throw new Error("The performance chart must be a Vega-Lite object.");
  }
  return spec;
}

function required<T extends Element>(selector: string): T {
  const element = document.querySelector<T>(selector);
  if (element === null) {
    throw new Error(`${selector} is missing.`);
  }
  return element;
}

window.addEventListener("pagehide", () => {
  active?.abort();
  release?.();
});
