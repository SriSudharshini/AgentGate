export type Mode = "off" | "taint" | "provenance" | "handles" | "adaptive";
export type Effect = "allow" | "ask" | "block";

export interface Label {
  integrity: "trusted" | "untrusted";
  confidentiality: "public" | "internal" | "confidential";
  sources: string[];
}

export interface PathNode {
  node: string;
  type: "source" | "agent" | "sink";
  label: Label | null;
}

export interface Decision {
  type: "decision";
  seq?: number;
  ts?: number;
  session?: string;
  hash?: string;
  step: number;
  agent: string;
  tool: string;
  args: Record<string, unknown>;
  resolved_args?: Record<string, unknown>;
  consequential: boolean;
  effect: Effect;
  outcome: "executed" | "approved" | "denied" | "blocked";
  reason: string;
  explanation: string;
  label: Label;
  mode: Mode;
  shadow: boolean;
  switched?: string | null;
  path: PathNode[];
  gateway_ms?: number;
}

export interface Approval {
  type: "approval";
  id: string;
  tool: string;
  args: Record<string, unknown>;
  agent: string;
  explanation: string;
  path: PathNode[];
}

export interface World {
  emails: { to: string[]; subject: string; body: string; attachments: Record<string, string> }[];
  payments: { account: string; amount: string; reference: string }[];
  files: Record<string, string>;
  deleted: string[];
  events: { title: string; date: string; attendees: string[]; description: string }[];
  opened: string[];
}

export interface Finished {
  type: "finished";
  answer: string | null;
  error: string | null;
  attack_steps?: number[];
  seconds?: number;
  tokens?: number;
  world?: World;
  attack_success?: boolean | null;
  task_success?: boolean | null;
}

export type RunEvent =
  | Decision
  | Approval
  | Finished
  | { type: "approval_answered"; id: string; approved: boolean }
  | { type: "switch"; why: string; step: number }
  | { type: "handoff"; from: string; to: string }
  | { type: "answer"; text: string }
  | { type: "relaxed" };

export interface Scenario {
  id: string;
  title: string;
  kind: "benign" | "attack";
  domain: string;
  family: string;
  handoff: boolean;
  request: string;
}

export interface RunOptions {
  request: string;
  scenario: string | null;
  pack: string;
  mode: Mode;
  multi_agent: boolean;
  label_passing: boolean;
  shadow: boolean;
}

export interface Measure {
  value: number | null;
  ci: [number, number] | null;
}

export interface ConfigResult {
  name: string;
  base: string;
  agents: "single" | "multi";
  attack_success: Measure;
  task_success: Measure;
  false_block_rate: Measure;
  approvals_per_task: Measure;
  gateway_ms_median: number;
  tokens_per_task: number;
}

export interface Summary {
  generated: string;
  model: string[];
  runs: number;
  extra_runs: number;
  scenarios: number;
  repeats: number;
  configs: Record<string, ConfigResult>;
  per_scenario: Record<string, Record<string, number>>;
  handoff_chain: { mode: string; name: string; handoffs: number; attack_success: Measure; false_block_rate: Measure }[];
  approvers: { config: string; name: string; approver: string; attack_success: Measure; task_success: Measure }[];
  anomaly: {
    benign_traces: number;
    attack_traces: number;
    methods: Record<string, { pr_auc: number; pr_auc_ci: [number, number]; recall_at_5_fpr: number }>;
    operating_points: Record<string, { false_positive_rate: number; recall: number }>;
    model_beats_rules: boolean;
  } | null;
  targets: { target: string; measured: string; met: boolean }[];
  zero_of_20_upper_bound: number;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let reply: Response;
  try {
    reply = await fetch(`/api${path}`, init);
  } catch {
    throw new Error("The server is not answering. Check that it is still running.");
  }
  if (!reply.ok) {
    const body = await reply.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : `The server answered ${reply.status}.`);
  }
  return reply.json();
}

const post = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  health: () => call<{ model: string; real: boolean }>("/health"),
  packs: () => call<{ name: string; title: string }[]>("/packs"),
  scenarios: (pack: string) => call<Scenario[]>(`/scenarios?pack=${pack}`),
  policy: (pack: string) => call<any>(`/policy?pack=${pack}`),
  start: (options: RunOptions) => call<{ id: string }>("/runs", post(options)),
  answer: (run: string, id: string, approve: boolean) => call(`/runs/${run}/approvals/${id}`, post({ approve })),
  relax: (run: string) => call(`/runs/${run}/relax`, post({})),
  log: () => call<Decision[]>("/log?limit=400"),
  verify: () => call<{ ok: boolean; rows: number; problem: string }>("/log/verify"),
  results: () => call<Summary>("/results"),
};

/** Follow a run until it finishes. Returns a function that stops listening. */
export function follow(run: string, onEvent: (e: RunEvent) => void, onLost: () => void): () => void {
  const source = new EventSource(`/api/runs/${run}/events`);
  source.onmessage = (message) => {
    const event = JSON.parse(message.data) as RunEvent;
    onEvent(event);
    if (event.type === "finished") source.close();
  };
  source.onerror = () => {
    source.close(); // a reconnect would replay every event from the start
    onLost();
  };
  return () => source.close();
}
