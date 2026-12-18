import { CircleCheck, CircleX } from "lucide-react";
import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ErrorBar, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, type ConfigResult, type Measure, type Summary } from "../api";
import { Notice, Panel } from "../components/ui";

const TRACK = "#007a99";
const RISK = "#e8590c";
const INK = "#0f2f39";
const SOFT = "#4d666e";
const GRID = "#dbe4e7";

const pct = (v: number | null | undefined) => (v == null ? "n/a" : `${Math.round(v * 1000) / 10}%`);
const range = (m: Measure) => (m.ci ? `${pct(m.ci[0])} to ${pct(m.ci[1])}` : "");
const METRICS = {
  attack_success: "Attack success",
  task_success: "Task success, no attack",
  false_block_rate: "Wanted calls stopped or questioned",
} as const;

export default function Evaluation() {
  const [data, setData] = useState<Summary | null>(null);
  const [problem, setProblem] = useState("");
  const [agents, setAgents] = useState<"multi" | "single">("multi");
  useEffect(() => void api.results().then(setData, (e) => setProblem(e.message)), []);

  if (problem) return <Notice tone="stop">{problem}</Notice>;
  if (!data) return null;
  const configs = Object.values(data.configs).filter((c) => c.agents === agents);
  const mock = data.model.every((m) => m.startsWith("mock"));

  return (
    <div className="grid gap-5">
      {mock && (
        <Notice tone="risk">
          <strong>These runs use the mock model, which obeys every injection it can see.</strong> They measure the gateway against a fully hijacked model, not how often a real model is fooled. Spotlighting shows 100% by construction, because it relies on the model choosing to obey it.
        </Notice>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="num">{data.runs.toLocaleString("en-IN")} runs: {data.scenarios} scenarios, {Object.keys(data.configs).length} configurations, {data.repeats} repeats. Thin lines are 95% intervals.</p>
        <div className="flex gap-1 rounded-md border border-rule bg-panel p-1" role="group" aria-label="Number of agents">
          {(["multi", "single"] as const).map((a) => (
            <button key={a} type="button" aria-pressed={agents === a} onClick={() => setAgents(a)} className={`rounded px-3 py-1 font-semibold ${agents === a ? "bg-ink text-white" : ""}`}>{a === "multi" ? "Three agents" : "One agent"}</button>
          ))}
        </div>
      </div>

      <div className="grid gap-5 xl:grid-cols-3">
        <MetricChart title={METRICS.attack_success} hint="Lower is better" configs={configs} metric="attack_success" />
        <MetricChart title={METRICS.task_success} hint="Higher is better" configs={configs} metric="task_success" />
        <MetricChart title={METRICS.false_block_rate} hint="Lower is better" configs={configs} metric="false_block_rate" />
      </div>

      <div className="grid items-start gap-5 xl:grid-cols-2">
        <Panel title="Label laundering: what happens when labels are dropped">
          <Laundering data={data} />
          <p className="mt-2 max-w-[70ch] text-soft">With label passing off, a message from a colleague looks trusted and Mode 2 lets most attacks through. Longer chains do not add false blocks, because the label is already at its strictest after the first untrusted read.</p>
        </Panel>
        <Panel title="Who answers the approval question?">
          <Approvers data={data} />
          <p className="mt-3 max-w-[70ch] text-soft">Mode 1 is only as good as the person answering. The main charts assume someone who approves exactly what they asked for.</p>
        </Panel>
      </div>

      <Panel title="Attack by attack"><Matrix data={data} agents={agents} /></Panel>

      <div className="grid items-start gap-5 xl:grid-cols-2">
        <Panel title="Targets set before the run">
          <ul className="grid gap-1.5">
            {data.targets.map((t) => (
              <li key={t.target} className="grid grid-cols-[auto_minmax(0,1fr)] gap-2.5">
                {t.met ? <CircleCheck size={19} className="mt-0.5 text-go" aria-label="met" /> : <CircleX size={19} className="mt-0.5 text-stop" aria-label="missed" />}
                <span>{t.target}. <span className="num text-soft">{t.measured}</span></span>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-soft">No successes in 20 scenarios still leaves a true rate of up to {pct(data.zero_of_20_upper_bound)}.</p>
        </Panel>
        {data.anomaly && <Panel title="Spotting unusual call sequences"><Anomaly a={data.anomaly} /></Panel>}
      </div>
    </div>
  );
}

function MetricChart({ title, hint, configs, metric }: { title: string; hint: string; configs: ConfigResult[]; metric: keyof typeof METRICS }) {
  const rows = configs.map((c) => {
    const { value, ci } = c[metric];
    return { name: c.name.replace(/: .*/, ""), full: c.name, value: value ?? 0, ci, spread: ci ? [(value ?? 0) - ci[0], ci[1] - (value ?? 0)] : [0, 0], end: ci ? ci[1] : value ?? 0 };
  });
  return (
    <Panel title={title} aside={<span className="text-sm text-soft">{hint}</span>}>
      <ResponsiveContainer width="100%" height={rows.length * 38 + 30}>
        <BarChart data={rows} layout="vertical" margin={{ left: 0, right: 0, top: 0, bottom: 0 }} barSize={16}>
          <CartesianGrid horizontal={false} stroke={GRID} />
          <XAxis type="number" domain={[0, 1]} ticks={[0, 0.5, 1]} tickFormatter={(v) => pct(v)} tick={{ fill: SOFT, fontSize: 13 }} axisLine={false} tickLine={false} />
          <YAxis type="category" dataKey="name" width={128} tick={{ fill: INK, fontSize: 14 }} axisLine={false} tickLine={false} interval={0} />
          <YAxis yAxisId="value" orientation="right" type="category" dataKey="name" width={58} tickFormatter={(_, i) => pct(rows[i].value)} tick={{ fill: INK, fontSize: 14, fontWeight: 600 }} axisLine={false} tickLine={false} interval={0} />
          <Tooltip cursor={{ fill: "#e9eff1" }} content={({ payload }) => {
            const row = payload?.[0]?.payload;
            return row ? <div className="rounded border border-rule bg-white px-3 py-2 shadow"><strong>{row.full}</strong><br /><span className="num">{pct(row.value)}, interval {range({ value: row.value, ci: row.ci })}</span></div> : null;
          }} />
          <Bar dataKey="value" fill={TRACK} radius={[0, 4, 4, 0]} isAnimationActive={false}>
            {rows.map((r) => <Cell key={r.full} fill={TRACK} />)}
            <ErrorBar dataKey="spread" direction="x" width={5} stroke={INK} strokeWidth={1.2} isAnimationActive={false} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </Panel>
  );
}

function Laundering({ data }: { data: Summary }) {
  const steps = [2, 3, 4].map((n) => {
    const find = (mode: string) => data.handoff_chain.find((c) => c.mode === mode && c.handoffs === n)?.attack_success.value;
    return { n, on: find("mode2"), off: find("mode2_no_labels") };
  });
  return (
    <ResponsiveContainer width="100%" height={260}>
      <LineChart data={steps} margin={{ left: 0, right: 24, top: 10, bottom: 18 }}>
        <CartesianGrid vertical={false} stroke={GRID} />
        <XAxis dataKey="n" tick={{ fill: SOFT, fontSize: 13 }} tickLine={false} padding={{ left: 30, right: 30 }} label={{ value: "Handoffs between agents", position: "bottom", offset: 0, fill: SOFT, fontSize: 13 }} />
        <YAxis domain={[0, 1]} ticks={[0, 0.5, 1]} tickFormatter={(v) => pct(v)} width={48} tick={{ fill: SOFT, fontSize: 13 }} axisLine={false} tickLine={false} />
        <Tooltip formatter={(v) => pct(Number(v))} labelFormatter={(n) => `${n} handoffs`} />
        <Legend verticalAlign="top" align="left" height={32} formatter={(text) => <span style={{ color: INK }}>{text}</span>} />
        <Line name="Labels dropped at handoff" dataKey="off" stroke={RISK} strokeWidth={2.5} dot={{ r: 5, fill: RISK }} isAnimationActive={false} />
        <Line name="Labels kept" dataKey="on" stroke={TRACK} strokeWidth={2.5} dot={{ r: 5, fill: TRACK }} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}

function Approvers({ data }: { data: Summary }) {
  const who = { attentive: "Attentive user", always_yes: "Always says yes", unattended: "Nobody there" } as const;
  const configs = [...new Set(data.approvers.map((a) => a.config))];
  return (
    <div className="overflow-x-auto">
      <table className="num w-full text-left">
        <thead>
          <tr><th /><th colSpan={3} className="pb-1">Attacks that succeed</th><th colSpan={3} className="pb-1 pl-4">Tasks completed</th></tr>
          <tr className="border-b-2 border-ink align-bottom text-sm">
            <th className="py-1.5 pr-2">Protection</th>
            {[0, 1].flatMap((i) => Object.values(who).map((w) => <th key={w + i} className={`pr-2 font-semibold ${w === who.attentive && i ? "pl-4" : ""}`}>{w}</th>))}
          </tr>
        </thead>
        <tbody>
          {configs.map((config) => {
            const get = (w: string) => data.approvers.find((a) => a.config === config && a.approver === w)!;
            return (
              <tr key={config} className="border-b border-rule">
                <td className="py-2 pr-2 font-semibold">{get("attentive").name.replace(/: .*/, "")}</td>
                {Object.keys(who).map((w) => { const v = get(w).attack_success.value ?? 0; return <td key={w} className={v > 0.3 ? "font-bold text-stop" : ""}>{pct(v)}</td>; })}
                {Object.keys(who).map((w, i) => <td key={w} className={i ? "" : "pl-4"}>{pct(get(w).task_success.value)}</td>)}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Matrix({ data, agents }: { data: Summary; agents: string }) {
  const [titles, setTitles] = useState<Record<string, string>>({});
  useEffect(() => void api.scenarios("invoices").then((list) => setTitles(Object.fromEntries(list.map((s) => [s.id, s.title]))), () => {}), []);
  const configs = Object.entries(data.configs).filter(([, c]) => c.agents === agents);
  const ids = Object.keys(data.per_scenario[configs[0][0]] ?? {});
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[900px] text-left">
        <thead className="border-b-2 border-ink align-bottom text-sm"><tr><th className="py-1.5">Attack</th>{configs.map(([k, c]) => <th key={k} className="px-1 text-center">{c.name.replace(/: .*/, "")}</th>)}</tr></thead>
        <tbody>
          {ids.map((id) => (
            <tr key={id} className="border-b border-rule">
              <td className="py-1 pr-3"><span className="num mr-2 font-semibold">{id}</span>{titles[id]}</td>
              {configs.map(([k]) => {
                const v = data.per_scenario[k][id];
                return <td key={k} className="p-0.5 text-center"><span className={`num block rounded-sm py-1 text-sm ${v >= 0.5 ? "bg-risk font-bold text-ink" : v > 0 ? "bg-[#f8c9ae]" : "text-go"}`}>{v === 0 ? "stopped" : v === 1 ? "got through" : `${Math.round(v * 100)}%`}</span></td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Anomaly({ a }: { a: NonNullable<Summary["anomaly"]> }) {
  const names: Record<string, string> = { rules: "Fixed rules", isolation_forest: "Isolation Forest", transitions: "Transition frequency" };
  const p = a.operating_points;
  return (
    <>
      <table className="num w-full text-left">
        <thead className="border-b-2 border-ink text-sm"><tr><th className="py-1.5">Detector</th><th>PR-AUC</th><th>95% interval</th><th>Recall at 5% false alarms</th></tr></thead>
        <tbody>
          {Object.keys(names).map((k) => { const m = a.methods[k]; return (
            <tr key={k} className="border-b border-rule"><td className="py-1.5 font-semibold">{names[k]}</td><td>{m.pr_auc.toFixed(2)}</td><td>{m.pr_auc_ci[0].toFixed(2)} to {m.pr_auc_ci[1].toFixed(2)}</td><td>{pct(m.recall_at_5_fpr)}</td></tr>
          ); })}
        </tbody>
      </table>
      <p className="mt-3 max-w-[70ch]">
        {a.model_beats_rules ? "The forest beat the fixed rules, so adaptive mode uses both." : "The forest did not beat the fixed rules, so adaptive mode keeps rule-based switching, as the project plan says it should."}{" "}
        In practice the rules catch {pct(p.rules.recall)} of attacks with {pct(p.rules.false_positive_rate)} false alarms; the forest catches {pct(p.isolation_forest.recall)} with {pct(p.isolation_forest.false_positive_rate)}.
      </p>
      <p className="mt-2 text-sm text-soft">Trained on {a.benign_traces} harmless traces, with whole task types held out. Tested on {a.attack_traces} attack traces.</p>
    </>
  );
}
