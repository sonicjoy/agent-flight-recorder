import { useEffect, useState } from "react";
import type { DataSource } from "./data";
import { content, cost, duration, tokens } from "./format";
import type { SpanBody, SpanRow } from "./types";

/** One span's details and its redacted input and output. Recorded content is untrusted, so
 *  it is only ever rendered as text inside <pre>: never as HTML or markdown. */
export function SpanPanel({ source, runId, span }: { source: DataSource; runId: string; span: SpanRow }) {
  const [body, setBody] = useState<SpanBody | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setBody(null);
    setError(null);
    source.getSpanBody(runId, span.id).then(
      (found) => live && setBody(found),
      (failed: unknown) => live && setError(String(failed)),
    );
    return () => {
      live = false;
    };
  }, [source, runId, span.id]);

  return (
    <section className="panel" aria-label="Span details">
      <h2>
        <span className={`kind kind-${span.kind}`}>{span.kind}</span> {span.name}
      </h2>
      <dl>
        <dt>Status</dt>
        <dd>{span.status}</dd>
        {span.model && (
          <>
            <dt>Model</dt>
            <dd>{span.model}</dd>
          </>
        )}
        <dt>Duration</dt>
        <dd>{duration(span.duration_ms)}</dd>
        <dt>Tokens</dt>
        <dd>{tokens(span.input_tokens, span.output_tokens) || "none"}</dd>
        <dt>Cost</dt>
        <dd>{cost(span.cost_usd, span.unpriced) || "none"}</dd>
      </dl>
      {span.error && <pre className="error">{span.error}</pre>}
      {error && <p className="error">Couldn't load this span: {error}</p>}
      {!error && body === null && <p className="muted">Loading…</p>}
      {body && (
        <>
          <h3>Input</h3>
          <pre>{content(body.input)}</pre>
          <h3>Output</h3>
          <pre>{content(body.output)}</pre>
        </>
      )}
    </section>
  );
}
