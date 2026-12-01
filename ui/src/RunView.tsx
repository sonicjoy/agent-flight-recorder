import { useEffect, useMemo, useState } from "react";
import type { DataSource } from "./data";
import { cost, duration, tokens, when } from "./format";
import { layout, MAX_INDENT } from "./layout";
import { SpanPanel } from "./SpanPanel";
import type { RunDetail } from "./types";

/** Rows drawn before "show all": a long Claude Code session can have thousands of spans. */
export const SHOWN_ROWS = 500;
const INDENT_PX = 14;

export function RunView({ source, id }: { source: DataSource; id: string }) {
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    let live = true;
    setDetail(null);
    setError(null);
    setSelected(null);
    setShowAll(false);
    source.getRun(id).then(
      (found) => live && setDetail(found),
      (failed: unknown) => live && setError(String(failed)),
    );
    return () => {
      live = false;
    };
  }, [source, id]);

  const bars = useMemo(() => (detail ? layout(detail.spans) : []), [detail]);

  if (error) return <p className="error">Couldn't load this run: {error}</p>;
  if (detail === null) return <p className="muted">Loading run…</p>;
  const { run, spans } = detail;
  const shown = showAll ? spans : spans.slice(0, SHOWN_ROWS);
  const span = spans.find((s) => s.id === selected) ?? null;

  return (
    <article className="run">
      <p>
        <a href="#/">← All runs</a>
      </p>
      <h1>{run.name ?? run.external_id}</h1>
      <p className="summary">
        <span className={`state state-${run.state}`}>{run.state}</span> {run.agent ?? run.source} · started{" "}
        {when(run.started_at)} · {duration(run.duration_ms)} · {tokens(run.input_tokens, run.output_tokens)} ·{" "}
        {cost(run.cost_usd, run.unpriced)}
        {Object.entries(run.grades).map(([key, value]) => (
          <span key={key} className="grade" title={key}>
            {key.split(".").slice(-2).join(".")}: {String(value)}
          </span>
        ))}
        {run.failure_modes.map((m, i) => (
          <span key={`${m.failure_mode}-${m.source}-${i}`} className="mode" title={`labelled by ${m.source}`}>
            {m.failure_mode}
          </span>
        ))}
      </p>
      <div className="layout">
        <div className="timeline" role="table" aria-label="Timeline">
          {spans.length === 0 && <p className="muted">no spans</p>}
          {shown.map((s, i) => {
            const bar = bars[i];
            if (!bar) return null;
            return (
              <div
                key={s.id}
                role="row"
                aria-label={`${s.kind} ${s.name}`}
                aria-selected={s.id === selected}
                data-status={s.status}
                tabIndex={0}
                className={`span${s.id === selected ? " selected" : ""}`}
                onClick={() => setSelected(s.id)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") setSelected(s.id);
                }}
              >
                <div className="label" style={{ paddingLeft: bar.indent * INDENT_PX }}>
                  {s.depth > MAX_INDENT && <span className="depth">{s.depth}</span>}
                  <span className={`kind kind-${s.kind}`}>{s.kind}</span> {s.name}
                  {s.model && <span className="muted"> {s.model}</span>}
                </div>
                <div className="track">
                  <div
                    className={`bar kind-${s.kind}${bar.open ? " open" : ""}`}
                    style={{ left: `${bar.left * 100}%`, width: `${bar.width * 100}%` }}
                  />
                </div>
                <div className="numbers">
                  {tokens(s.input_tokens, s.output_tokens)} {cost(s.cost_usd, s.unpriced)} {duration(s.duration_ms)}
                </div>
              </div>
            );
          })}
          {!showAll && spans.length > SHOWN_ROWS && (
            <button type="button" onClick={() => setShowAll(true)}>
              Show all {spans.length} spans
            </button>
          )}
        </div>
        {span && <SpanPanel source={source} runId={run.id} span={span} />}
      </div>
    </article>
  );
}
