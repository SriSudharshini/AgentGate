import { useEffect, useState } from "react";
import { api } from "../api";
import { Notice, Panel } from "../components/ui";

const ROLES: Record<string, string> = {
  destination: "where it goes",
  control: "what it does",
  payload: "carried text",
  file_ref: "attached file",
};

export default function PolicyPage() {
  const [packs, setPacks] = useState<{ name: string; title: string }[]>([]);
  const [pack, setPack] = useState("invoices");
  const [policy, setPolicy] = useState<any>(null);
  const [problem, setProblem] = useState("");

  useEffect(() => void api.packs().then(setPacks, (e) => setProblem(e.message)), []);
  useEffect(() => void api.policy(pack).then(setPolicy, (e) => setProblem(e.message)), [pack]);

  if (problem) return <Notice tone="stop">{problem}</Notice>;
  if (!policy) return null;
  const agents = Object.entries<any>(policy.agents).filter(([name]) => name !== "external");
  const tools = [...Object.keys(policy.sources), ...Object.keys(policy.sinks).filter((t) => !(t in policy.sources))];
  return (
    <div className="grid items-start gap-5 xl:grid-cols-2">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 xl:col-span-2">
        <p className="max-w-[80ch]">The gateway reads these rules from <code>packs/{pack}/policy.yaml</code>. Untrusted data may travel as content. It may not choose where something goes or what an action does.</p>
        <label className="flex items-center gap-2">Domain pack
          <select value={pack} onChange={(e) => setPack(e.target.value)} className="rounded border border-[#8aa1a9] bg-white p-1.5">
            {packs.map((p) => <option key={p.name} value={p.name}>{p.title}</option>)}
          </select>
        </label>
      </div>
      <Panel title="Labels given to incoming data">
        <table className="w-full text-left">
          <thead className="border-b-2 border-ink text-sm"><tr><th className="py-1.5">Tool</th><th>Trust</th><th>Sensitivity</th></tr></thead>
          <tbody>
            {Object.entries<any>(policy.sources).map(([tool, rule]) => (
              <tr key={tool} className="border-b border-rule">
                <td className="py-1.5 font-semibold">{tool.replaceAll("_", " ")}</td>
                {rule.derived ? <td colSpan={2} className="text-soft">same as the data that went in</td> : (
                  <><td className={rule.integrity === "untrusted" ? "text-risk-ink" : "text-track"}>{rule.integrity}</td><td>{rule.confidentiality}</td></>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
      <div className="grid gap-5">
        <Panel title="Actions that are checked">
          <ul className="grid gap-3">
            {Object.entries<any>(policy.sinks).map(([tool, rule]) => (
              <li key={tool}>
                <span className="font-semibold">{tool.replaceAll("_", " ")}</span>
                <ul className="mt-0.5 flex flex-wrap gap-x-5 text-soft">
                  {Object.entries<any>(rule.args).map(([name, arg]) => (
                    <li key={name}><span className={arg.role === "destination" || arg.role === "control" ? "font-semibold text-ink" : ""}>{name}</span>, {ROLES[arg.role]}{arg.safe_values.length > 0 && ` (${arg.safe_values.join(", ")} is ours)`}</li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </Panel>
        <Panel title="What each agent may use">
          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead className="border-b-2 border-ink text-sm"><tr><th className="py-1.5 pr-3">Tool</th>{agents.map(([name]) => <th key={name} className="pr-3">{name}</th>)}</tr></thead>
              <tbody>
                {tools.map((tool) => (
                  <tr key={tool} className="border-b border-rule">
                    <td className="py-1 pr-3">{tool.replaceAll("_", " ")}</td>
                    {agents.map(([name, rule]) => <td key={name} className="font-semibold text-track">{rule.tools.includes(tool) ? "yes" : <span className="font-normal text-[#7d939a]">no</span>}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
    </div>
  );
}
