/** The published fields (docs/designs/replay-ui.md §1), as the read API and the seed give them. */

export type RunRow = {
  id: string;
  external_id: string;
  source: string;
  agent: string | null;
  name: string | null;
  state: string;
  started_at: string;
  ended_at: string | null;
  duration_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_usd: string | null;
  unpriced: boolean;
  grades: Record<string, unknown>;
  failure_modes: { failure_mode: string; source: string }[];
};

export type SpanRow = {
  id: string;
  parent_id: string | null;
  depth: number;
  kind: string;
  name: string;
  model: string | null;
  status: string;
  error: string | null;
  started_at: string;
  ended_at: string | null;
  offset_ms: number;
  duration_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_usd: string | null;
  unpriced: boolean;
};

export type RunDetail = { run: RunRow; spans: SpanRow[] };

export type SpanBody = { input: unknown; output: unknown };

/** What the run list asks for: the read API's query parameters (§2, step 10). `since` and
 *  `until` are ISO times with an offset; `cursor` is a `next` from an earlier page. */
export type RunQuery = {
  limit: number;
  source?: string;
  agent?: string;
  status?: string;
  since?: string;
  until?: string;
  cursor?: string;
};

/** One page of runs, and the cursor for the page after it (null on the last page). */
export type RunPage = { runs: RunRow[]; next: string | null };
