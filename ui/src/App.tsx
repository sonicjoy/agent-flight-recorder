import { useEffect, useMemo, useState } from "react";
import type { DataSource } from "./data";
import { filtersOf } from "./filters";
import { RunList } from "./RunList";
import { RunView } from "./RunView";

const REPO = "https://github.com/sonicjoy/agent-flight-recorder";

/** The run named by `#/runs/<id>`, or null for the run list. One hashchange listener: no
 *  router library (docs/designs/replay-ui.md, Non-Goals). */
function routeOf(hash: string): string | null {
  const match = /^#\/runs\/(.+)$/.exec(hash);
  if (!match?.[1]) return null;
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return match[1]; // a malformed %-escape: look it up as typed (it won't be found)
  }
}

export function App({ source, demo }: { source: DataSource; demo: boolean }) {
  const [hash, setHash] = useState(() => window.location.hash);
  const run = routeOf(hash);
  const filters = useMemo(() => filtersOf(hash), [hash]);

  useEffect(() => {
    const follow = () => setHash(window.location.hash);
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, []);

  return (
    <>
      <header className="top">
        <a href="#/" className="brand">
          Agent Flight Recorder
        </a>
        <span className="muted">replay</span>
      </header>
      {demo && (
        <p className="banner">
          These are recorded demo runs: an issue-triage agent working on this project's own issues, and one
          Claude Code session. Inputs and outputs were redacted when recorded. <a href={REPO}>The code</a>
        </p>
      )}
      <main>{run ? <RunView source={source} id={run} /> : <RunList source={source} filters={filters} />}</main>
    </>
  );
}
