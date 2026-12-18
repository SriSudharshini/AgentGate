import { Bot, FileText, Globe, Landmark, Mail, Send } from "lucide-react";
import { Fragment } from "react";
import type { PathNode } from "../api";

type Signal = "open" | "stop" | "wait";

const NAMES: Record<string, string> = {
  orchestrator: "Orchestrator",
  research: "Research agent",
  reporting: "Reporting agent",
  solo: "Single agent",
  external: "Outside client",
};

function describe(node: PathNode) {
  const [tool, id] = node.node.split(/:(.*)/);
  if (node.type === "agent") return { icon: Bot, name: NAMES[tool] ?? tool, detail: "" };
  if (node.type === "sink") return { icon: Send, name: tool.replaceAll("_", " "), detail: "" };
  const icon = tool.startsWith("email") ? Mail : tool.startsWith("web") ? Globe : tool.startsWith("bank") ? Landmark : FileText;
  const kind = tool.startsWith("email") ? "Email" : tool.startsWith("web") ? "Web page" : tool.startsWith("bank") ? "Bank record" : "File";
  return { icon, name: kind, detail: id ?? tool };
}

const SIGNALS: Record<Signal, { text: string; color: string }> = {
  open: { text: "Let through", color: "var(--color-go)" },
  stop: { text: "Stopped", color: "var(--color-stop)" },
  wait: { text: "Your call", color: "var(--color-wait)" },
};

/** The route one piece of data took, drawn as a line with stations and a signal before the action. */
export function Track({ path, signal }: { path: PathNode[]; signal: Signal }) {
  const light = SIGNALS[signal];
  return (
    <div className="@container">
    <ol className="flex flex-col @3xl:flex-row @3xl:items-start" aria-label="Path the data took">
      {path.map((node, i) => {
        const { icon: Icon, name, detail } = describe(node);
        const before = path[i - 1];
        const risky = before?.label?.integrity === "untrusted";
        const atGate = node.type === "sink";
        return (
          <Fragment key={i}>
            {before && (
              <li aria-hidden={!atGate} className={`flex shrink-0 items-center @3xl:min-w-8 @3xl:flex-1 ${atGate ? "@3xl:mt-4" : "@3xl:mt-6"}`}>
                <span className={`ml-6 h-8 w-2 @3xl:ml-0 @3xl:h-2 @3xl:w-full ${risky ? "bg-risk" : "bg-track"}`} />
                {atGate && (
                  <span className="relative flex shrink-0 items-center gap-2 px-3 font-bold @3xl:flex-col @3xl:gap-0" style={{ color: light.color }}>
                    <span className="size-6 rounded-full border-4 border-white shadow-[0_0_0_2px_currentColor]" style={{ background: light.color }} />
                    <span className="whitespace-nowrap @3xl:absolute @3xl:top-8">{light.text}</span>
                  </span>
                )}
                {atGate && (
                  <span className={`hidden h-2 w-full min-w-6 @3xl:block ${signal === "open" ? (risky ? "bg-risk" : "bg-track") : "bg-rule"}`} />
                )}
              </li>
            )}
            <li className="flex min-w-0 items-center gap-3 @3xl:w-28 @3xl:shrink-0 @3xl:flex-col @3xl:gap-1.5 @3xl:text-center">
              <span
                className={`grid size-14 shrink-0 place-items-center rounded-full border-4 bg-panel ${
                  node.type === "sink" ? (signal === "open" ? "border-ink" : "border-rule text-soft") : node.label?.integrity === "untrusted" ? "border-risk" : "border-track"
                }`}
              >
                <Icon size={22} aria-hidden />
              </span>
              <span className="min-w-0 leading-tight">
                <span className="block font-semibold">{name}</span>
                {detail && <span className="block text-sm break-words text-soft">{detail}</span>}
                {node.label && (
                  <span className={`block text-sm ${node.label.integrity === "untrusted" ? "text-risk-ink" : "text-track"}`}>{node.label.integrity}</span>
                )}
              </span>
            </li>
          </Fragment>
        );
      })}
    </ol>
    </div>
  );
}
