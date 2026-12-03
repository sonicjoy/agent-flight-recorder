import { type FormEvent, useEffect, useState } from "react";
import type { DataSource } from "./data";
import { type Filters, hashOf, queryOf, RUN_STATES } from "./filters";
import { cost, duration, tokens, when } from "./format";
import type { RunPage } from "./types";

const LIMIT = 100;

function FilterForm({ filters, page }: { filters: Filters; page: RunPage | null }) {
  const [draft, setDraft] = useState<Filters>(filters);
  useEffect(() => setDraft(filters), [filters]);
  const set = (key: keyof Filters) => (event: { target: { value: string } }) =>
    setDraft((d) => ({ ...d, [key]: event.target.value }));
  const apply = (event: FormEvent) => {
    event.preventDefault();
    window.location.hash = hashOf({ ...draft, cursor: undefined }); // new filters start at the newest
  };
  // suggestions from the page shown: the API has no list of agents or sources
  const seen = (pick: (r: RunPage["runs"][number]) => string | null) =>
    [...new Set((page?.runs ?? []).map(pick).filter((v): v is string => !!v))].sort();
  return (
    <form className="filters" onSubmit={apply}>
      <label>
        Agent <input value={draft.agent ?? ""} onChange={set("agent")} list="agents" />
      </label>
      <datalist id="agents">{seen((r) => r.agent).map((v) => <option key={v} value={v} />)}</datalist>
      <label>
        Source <input value={draft.source ?? ""} onChange={set("source")} list="sources" />
      </label>
      <datalist id="sources">{seen((r) => r.source).map((v) => <option key={v} value={v} />)}</datalist>
      <label>
        State{" "}
        <select value={draft.status ?? ""} onChange={set("status")}>
          <option value="">any</option>
          {RUN_STATES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
      </label>
      <label>
        From <input type="date" value={draft.from ?? ""} onChange={set("from")} />
      </label>
      <label>
        To <input type="date" value={draft.to ?? ""} onChange={set("to")} />
      </label>
      <button type="submit">Apply</button>
      <a href="#/">Clear filters</a>
    </form>
  );
}

export function RunList({ source, filters = {} }: { source: DataSource; filters?: Filters }) {
  const [page, setPage] = useState<RunPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const key = hashOf(filters);

  useEffect(() => {
    let live = true;
    setPage(null);
    setError(null);
    source.listRuns(queryOf(filters, LIMIT)).then(
      (found) => live && setPage(found),
      (failed: unknown) => live && setError(String(failed)),
    );
    return () => {
      live = false;
    };
    // `key` stands for `filters`: a new object with the same values asks nothing new
  }, [source, key]);

  const filtered = Object.keys(filters).some((k) => k !== "cursor");
  const form = <FilterForm filters={filters} page={page} />;
  if (error) return <>{form}<p className="error">Couldn't load runs: {error}</p></>;
  if (page === null) return <>{form}<p className="muted">Loading runs…</p></>;
  const runs = page.runs;
  const pager = (
    <nav className="pager">
      {filters.cursor && <a className="newest" href={hashOf({ ...filters, cursor: undefined })}>← Newest runs</a>}
      {page.next && <a href={hashOf({ ...filters, cursor: page.next })}>Older runs →</a>}
    </nav>
  );
  if (runs.length === 0) {
    // a stale link, or runs that left the filter between pages
    const empty = filters.cursor
      ? "No runs on this page."
      : filtered
        ? "No runs match these filters."
        : "No runs recorded yet.";
    return (
      <>
        {form}
        <p className="muted">{empty}</p>
        {pager}
      </>
    );
  }
  return (
    <>
    {form}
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
    {pager}
    </>
  );
}
