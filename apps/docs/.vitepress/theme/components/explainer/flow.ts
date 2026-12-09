export type FigureName =
  | "notebook"
  | "host"
  | "weekly"
  | "monthly"
  | "encoding"
  | "recording"
  | "reader";

export type FlowNodeId = "notebook" | "host" | "client" | "recording" | "reader";

export interface FlowNode {
  readonly id: FlowNodeId;
  readonly label: string;
  /** The node's concrete name in the quickstart run. */
  readonly name: string;
  /** How the node hands off to the next one. */
  readonly edge?: string;
}

export const flowNodes: ReadonlyArray<FlowNode> = [
  { id: "notebook", label: "Notebook", name: "report.py", edge: "runs in" },
  { id: "host", label: "Host", name: "marimo edit", edge: "commands and events" },
  { id: "client", label: "marimo-export", name: "marimo-export record", edge: "writes" },
  { id: "recording", label: "Recording", name: "dist/report", edge: "read by" },
  { id: "reader", label: "Reader", name: "@marimo-team/marimo-export" },
];

export interface StepPlan {
  /** The flow nodes the step involves. */
  readonly at: ReadonlyArray<FlowNodeId>;
  /** How many beats the step's animation runs. */
  readonly beats: number;
}

const wire: ReadonlyArray<FlowNodeId> = ["host", "client"];

/** One plan per `state` of each figure. */
export const stepPlans: Record<FigureName, ReadonlyArray<StepPlan>> = {
  notebook: [
    { at: ["notebook"], beats: 3 },
    { at: ["notebook", "client"], beats: 3 },
    { at: ["notebook", "client"], beats: 2 },
  ],
  host: [
    { at: wire, beats: 2 },
    { at: wire, beats: 5 },
    { at: wire, beats: 5 },
    { at: wire, beats: 8 },
    { at: wire, beats: 3 },
  ],
  weekly: [
    { at: wire, beats: 4 },
    { at: wire, beats: 3 },
    { at: wire, beats: 8 },
    { at: wire, beats: 4 },
  ],
  monthly: [
    { at: wire, beats: 5 },
    { at: wire, beats: 5 },
    { at: wire, beats: 7 },
    { at: wire, beats: 4 },
  ],
  encoding: [
    { at: wire, beats: 2 },
    { at: ["host"], beats: 3 },
    { at: ["host"], beats: 2 },
    { at: ["reader"], beats: 1 },
  ],
  recording: [
    { at: ["client", "recording"], beats: 4 },
    { at: ["client", "recording"], beats: 2 },
    { at: ["client", "recording"], beats: 7 },
  ],
  reader: [
    { at: ["recording", "reader"], beats: 3 },
    { at: ["recording", "reader"], beats: 4 },
    { at: ["recording", "reader"], beats: 6 },
  ],
};
