import { Fragment, useEffect, useState } from "react";
import { api, type Decision } from "../api";
import { Track } from "../components/Track";
import { callSummary, MODE_NAMES, Notice, outcomeOf, Panel } from "../components/ui";

export default function Log() {
  const [rows, setRows] = useState<Decision[] | null>(null);
  const [all, setAll] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const [chain, setChain] = useState<{ ok: boolean; rows: number; problem: string } | null>(null);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    api.log().then(setRows, (e) => setProblem(e.message));
    api.verify().then(setChain, (e) => setProblem(e.message));
  }, []);

  const shown = rows?.filter((r) => all || r.consequential || r.effect !== "allow") ?? [];
  return (
    <div className="grid gap-5">
      {problem && <Notice tone="stop">{problem}</Notice>}
      {chain && (
        <Notice tone={chain.ok ? "plain" : "stop"}>
          {chain.ok
            ? `The log is intact. ${chain.rows.toLocaleString("en-IN")} rows checked: each one is chained to the row before it by hash.`
            : `The log has been tampered with: ${chain.problem}.`}
        </Notice>
      )}
      <Panel
        title="Decisions"
        aside={
          <label className="flex cursor-pointer items-center gap-2">
            <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} className="size-4 accent-track" /> Include reads and handoffs
          </label>
        }
      >
        {rows && !shown.length && <p>No decisions yet. Run a task in the workspace and come back.</p>}
        {shown.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead className="border-b-2 border-ink text-sm">
                <tr>{["Row", "Time", "Session", "Agent", "Tool", "What it asked for", "Mode", "Result"].map((h) => <th key={h} className="py-1.5 pr-3">{h}</th>)}</tr>
              </thead>
              <tbody>
                {shown.map((r) => (
                  <Fragment key={r.seq}>
                    <tr onClick={() => setOpen(open === r.seq ? null : r.seq!)} className={`cursor-pointer border-b border-rule align-top ${open === r.seq ? "bg-[#e3f1f4]" : "hover:bg-page"}`}>
                      <td className="num py-2 pr-3 pl-1"><button type="button" aria-expanded={open === r.seq} className="underline decoration-rule underline-offset-4">{r.seq}</button></td>
                      <td className="num py-2 pr-3 whitespace-nowrap">{new Date(r.ts! * 1000).toLocaleTimeString("en-IN")}</td>
                      <td className="num py-2 pr-3">{r.session?.slice(0, 6)}</td>
                      <td className="py-2 pr-3">{r.agent}</td>
                      <td className="py-2 pr-3 font-semibold">{r.tool.replaceAll("_", " ")}</td>
                      <td className="max-w-[40ch] truncate py-2 pr-3 text-soft">{callSummary(r.args)}</td>
                      <td className="py-2 pr-3 whitespace-nowrap">{MODE_NAMES[r.mode]}</td>
                      <td className="py-2 pr-1">{outcomeOf(r)}</td>
                    </tr>
                    {open === r.seq && (
                      <tr className="border-b border-rule">
                        <td colSpan={8} className="px-1 py-4">
                          <p className="max-w-[90ch]">{r.explanation}</p>
                          {r.path.length > 0 && <div className="max-w-5xl py-5"><Track path={r.path} signal={r.outcome === "executed" || r.outcome === "approved" ? "open" : "stop"} /></div>}
                          <p className="num mt-2 text-sm break-all text-soft">Row hash {r.hash}</p>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
