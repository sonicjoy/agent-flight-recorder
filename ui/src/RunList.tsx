import { useEffect, useState } from "react";
import type { DataSource } from "./data";
import { cost, duration, tokens, when } from "./format";
import type { RunRow } from "./types";

const LIMIT = 100;

export function RunList({ source }: { source: DataSource }) {
  const [runs, setRuns] = useState<RunRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    source.listRuns(LIMIT).then(
      (found) => live && setRuns(found),
      (failed: unknown) => live && setError(String(failed)),
    );
    return () => {
      live = false;
    };
  }, [source]);

  if (error) return <p className="error">Couldn't load runs: {error}</p>;
  if (runs === null) return <p className="muted">Loading runs…</p>;
  if (runs.length === 0) return <p className="muted">No runs recorded yet.</p>;
  return (
    <>
    {runs.length === LIMIT && <p className="muted">The newest {LIMIT} runs.</p>}
    <table className="runs">
      <thead>
        <tr>
          <th>Run</th>
          <th>Agent</th>
          <th>State</th>
          <th>Started</th>
          <th>Duration</th>
          <th>Tokens</th>
          <th>Cost</th>
          <th>Failure modes</th>
        </tr>
      </thead>
      <tbody>
        {runs.map((run) => (
          <tr key={run.id}>
            <td>
              <a href={`#/runs/${encodeURIComponent(run.id)}`}>{run.name ?? run.external_id}</a>
            </td>
            <td>
              {run.agent ?? run.source}
              {run.agent && <span className="muted"> ({run.source})</span>}
            </td>
            <td>
              <span className={`state state-${run.state}`}>{run.state}</span>
            </td>
            <td>{when(run.started_at)}</td>
            <td>{duration(run.duration_ms)}</td>
            <td>{tokens(run.input_tokens, run.output_tokens)}</td>
            <td>{cost(run.cost_usd, run.unpriced)}</td>
            <td>
              {run.failure_modes.map((m, i) => (
                <span key={`${m.failure_mode}-${m.source}-${i}`} className="mode" title={`labelled by ${m.source}`}>
                  {m.failure_mode}
                </span>
              ))}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
    </>
  );
}
