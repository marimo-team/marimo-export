import { openRecording, type Recording } from "@marimo-team/marimo-export/recording";

import "./style.css";

type StateName = "weekly" | "monthly";

interface Summary {
  readonly days: number;
  readonly label: string;
}

const app = required<HTMLElement>("#app");
const dayCount = required<HTMLElement>("#day-count");
const errorPanel = required<HTMLElement>("#error-panel");
const reportHost = required<HTMLElement>("#report-output");
const stateLabel = required<HTMLElement>("#state-label");
const status = required<HTMLElement>("#status");
const summaryHost = required<HTMLElement>("#summary-json");
const summaryLabel = required<HTMLElement>("#summary-label");
const stateButtons = [...document.querySelectorAll<HTMLButtonElement>("[data-state]")];

let recording: Recording | undefined;
let active: AbortController | undefined;
let revision = 0;

void start();

async function start(): Promise<void> {
  try {
    const opened = await openRecording("./recording/");
    recording = opened;
    for (const button of stateButtons) {
      button.addEventListener("click", () => selectState(stateName(button.dataset.state)));
    }
    selectState(stateName(location.hash.slice(1)));
  } catch (error) {
    console.error(error);
    showError();
  }
}

function selectState(name: StateName): void {
  if (recording === undefined) return;
  const currentRevision = ++revision;
  active?.abort();
  const controller = new AbortController();
  active = controller;
  setBusy(name, true);
  history.replaceState(null, "", `#${name}`);
  void renderState(name, recording, currentRevision, controller);
}

async function renderState(
  name: StateName,
  source: Recording,
  currentRevision: number,
  controller: AbortController,
): Promise<void> {
  const { signal } = controller;
  try {
    const state = await source.state(name, { signal });
    const { summary: summaryRead, report: reportRead } = state.reads;
    if (
      summaryRead?.media.mimetype !== "application/json" ||
      reportRead?.media.mimetype !== "text/markdown"
    ) {
      throw new Error("The recording must contain a JSON summary and a rendered report.");
    }
    const [summaryData, reportData] = await Promise.all([
      source.media(summaryRead.media, { signal }),
      source.media(reportRead.media, { signal }),
    ]);
    signal.throwIfAborted();
    if (currentRevision !== revision) return;
    const decode = new TextDecoder("utf-8", { fatal: true });
    const summary = parseSummary(summaryData);
    const parsed = new DOMParser().parseFromString(decode.decode(reportData), "text/html");
    dayCount.textContent = String(summary.days);
    stateLabel.textContent = `${name === "weekly" ? "Weekly" : "Monthly"} state`;
    summaryLabel.textContent = summary.label;
    summaryHost.textContent = JSON.stringify(summary, null, 2);
    reportHost.replaceChildren(...parsed.body.childNodes);
    errorPanel.hidden = true;
    setBusy(name, false);
  } catch (error) {
    if (!signal.aborted && currentRevision === revision) {
      console.error(error);
      showError();
    }
  } finally {
    if (active === controller) active = undefined;
  }
}

function setBusy(name: StateName, busy: boolean): void {
  app.setAttribute("aria-busy", String(busy));
  for (const button of stateButtons) {
    const selected = button.dataset.state === name;
    button.setAttribute("aria-pressed", String(selected));
  }
  status.textContent = busy ? `Loading ${name}` : `${name} report ready`;
}

function stateName(value: string | undefined): StateName {
  return value === "monthly" ? "monthly" : "weekly";
}

function parseSummary(bytes: Uint8Array): Summary {
  const value: unknown = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
  if (value === null || !(value instanceof Object) || !("days" in value) || !("label" in value)) {
    throw new Error("The recording contains an invalid summary.");
  }
  const days = Number(value.days);
  const label = `Last ${days} days`;
  if (!Number.isSafeInteger(value.days) || value.label !== label) {
    throw new Error("The report window is invalid.");
  }
  return { days, label };
}

function showError(): void {
  app.setAttribute("aria-busy", "false");
  errorPanel.hidden = false;
  status.textContent = "The recorded report could not be opened";
}

function required<Element extends HTMLElement>(selector: string): Element {
  const element = document.querySelector<Element>(selector);
  if (element === null) throw new Error(`Required element ${selector} is missing.`);
  return element;
}
