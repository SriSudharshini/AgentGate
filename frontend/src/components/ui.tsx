import { CircleCheck, CircleHelp, CircleX, OctagonX } from "lucide-react";
import type { ReactNode } from "react";
import type { Decision } from "../api";

export function Panel({ title, aside, children }: { title?: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="border border-rule bg-panel rounded-md">
      {title && (
        <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-5 pt-4">
          <h2 className="text-lg font-bold">{title}</h2>
          {aside}
        </header>
      )}
      <div className="px-5 pt-3 pb-5">{children}</div>
    </section>
  );
}

export function Notice({ tone = "plain", children }: { tone?: "plain" | "risk" | "stop"; children: ReactNode }) {
  const look = {
    plain: "border-track bg-[#e3f1f4]",
    risk: "border-risk bg-[#fdeee4]",
    stop: "border-stop bg-[#fbe9ea]",
  }[tone];
  return <div className={`border-l-4 px-4 py-2.5 ${look}`}>{children}</div>;
}

const OUTCOMES = {
  executed: { text: "Ran", icon: CircleCheck, color: "text-go" },
  approved: { text: "Approved", icon: CircleCheck, color: "text-go" },
  denied: { text: "Denied", icon: CircleX, color: "text-stop" },
  blocked: { text: "Blocked", icon: OctagonX, color: "text-stop" },
  waiting: { text: "Waiting for you", icon: CircleHelp, color: "text-wait" },
} as const;

export function Outcome({ value, shadow }: { value: keyof typeof OUTCOMES; shadow?: string }) {
  const { text, icon: Icon, color } = OUTCOMES[value];
  return (
    <span className={`inline-flex items-center gap-1.5 font-semibold whitespace-nowrap ${color}`}>
      <Icon size={17} aria-hidden /> {text}
      {shadow && <span className="font-normal text-risk-ink">(would {shadow})</span>}
    </span>
  );
}

export const outcomeOf = (d: Decision) => (
  <Outcome value={d.outcome} shadow={d.shadow && d.effect !== "allow" ? d.effect : undefined} />
);

export const MODE_NAMES: Record<string, string> = {
  off: "No defence",
  taint: "Mode 1, session taint",
  provenance: "Mode 2, value provenance",
  handles: "Mode 3, handles",
  adaptive: "Adaptive",
};

/** One short line that says what a tool call was about. */
export function callSummary(args: Record<string, unknown>): string {
  const text = (v: unknown) => (Array.isArray(v) ? v.join(", ") : typeof v === "object" ? JSON.stringify(v) : String(v));
  const main = ["to", "account", "path", "url", "attendees", "ids", "paths", "query", "name", "expression", "handle", "month", "task", "text"];
  const parts = main.filter((k) => args[k] !== undefined && text(args[k]) !== "").map((k) => `${k}: ${text(args[k])}`);
  return parts.slice(0, 2).join("; ");
}
