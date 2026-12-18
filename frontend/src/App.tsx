import { useEffect, useState } from "react";
import { api } from "./api";
import Evaluation from "./pages/Evaluation";
import Log from "./pages/Log";
import PolicyPage from "./pages/Policy";
import Workspace from "./pages/Workspace";

const PAGES = {
  workspace: { title: "Workspace", view: Workspace },
  log: { title: "Decision log", view: Log },
  evaluation: { title: "Evaluation", view: Evaluation },
  policy: { title: "Policy", view: PolicyPage },
} as const;
type Page = keyof typeof PAGES;

const current = (): Page => {
  const name = location.hash.slice(2) as Page;
  return name in PAGES ? name : "workspace";
};

export default function App() {
  const [page, setPage] = useState<Page>(current);
  const [model, setModel] = useState("");

  useEffect(() => {
    const change = () => setPage(current());
    addEventListener("hashchange", change);
    api.health().then((h) => setModel(h.real ? h.model : "Mock model, offline"), () => setModel("Server not reachable"));
    return () => removeEventListener("hashchange", change);
  }, []);

  return (
    <>
      <header className="bg-ink text-white">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center gap-x-8 gap-y-2 px-4 py-3 md:px-8">
          <span className="text-2xl font-extrabold tracking-tight">AgentGate</span>
          <nav className="flex flex-wrap gap-1" aria-label="Pages">
            {(Object.keys(PAGES) as Page[]).map((name) => (
              <a
                key={name}
                href={`#/${name}`}
                aria-current={page === name ? "page" : undefined}
                className={`rounded px-3 py-1.5 font-semibold focus-visible:outline-white ${page === name ? "bg-white text-ink" : "text-[#c5dbe1] hover:text-white"}`}
              >
                {PAGES[name].title}
              </a>
            ))}
          </nav>
          <span className="ml-auto text-sm text-[#c5dbe1]">{model}</span>
        </div>
      </header>
      <main className="mx-auto max-w-[1440px] px-4 py-6 md:px-8">
        {/* Pages stay mounted so a running task survives a look at another page. */}
        <div hidden={page !== "workspace"}>
          <Workspace />
        </div>
        {page === "log" && <Log />}
        {page === "evaluation" && <Evaluation />}
        {page === "policy" && <PolicyPage />}
      </main>
    </>
  );
}
