import type { RunDetail, RunRow, SpanBody, SpanRow } from "./types";

/** Where the app's data comes from: the read API, or the committed demo seed. Nothing else
 *  in the app knows which (docs/designs/replay-ui.md §4). */
export type DataSource = {
  listRuns(limit: number): Promise<RunRow[]>;
  getRun(id: string): Promise<RunDetail>;
  getSpanBody(runId: string, spanId: string): Promise<SpanBody>;
};

const SEED_VERSION = 1;

async function getJson<T>(fetcher: typeof fetch, url: string): Promise<T> {
  const response = await fetcher(url);
  if (!response.ok) throw new Error(`${url}: ${response.status}`);
  return (await response.json()) as T;
}

export function apiSource(fetcher: typeof fetch = fetch): DataSource {
  const path = (value: string) => encodeURIComponent(value);
  return {
    async listRuns(limit) {
      return (await getJson<{ runs: RunRow[] }>(fetcher, `/v1/runs?limit=${limit}`)).runs;
    },
    async getRun(id) {
      const { run, spans } = await getJson<RunDetail>(fetcher, `/v1/runs/${path(id)}`);
      return { run, spans };
    },
    async getSpanBody(runId, spanId) {
      const url = `/v1/runs/${path(runId)}/spans/${path(spanId)}`;
      const { input, output } = await getJson<SpanBody>(fetcher, url);
      return { input, output };
    },
  };
}

type SeedSpan = SpanRow & {
  external_id: string;
  parent_external_id: string | null;
  usage: Record<string, unknown>;
  input: unknown;
  output: unknown;
};
type Seed = {
  schema_version: number;
  runs: { run: RunRow; spans: SeedSpan[] }[];
};

// Every SpanRow field, checked both ways: a field added to SpanRow and not here fails tsc.
const SPAN_FIELDS = {
  id: 1, parent_id: 1, depth: 1, kind: 1, name: 1, model: 1, status: 1, error: 1, started_at: 1,
  ended_at: 1, offset_ms: 1, duration_ms: 1, input_tokens: 1, output_tokens: 1, cost_usd: 1,
  unpriced: 1,
} satisfies Record<keyof SpanRow, 1>;

/** The published row only: the seed also carries what a load needs (ids from the trace,
 *  pricing inputs, the body), which the timeline has no use for. */
function published(span: SeedSpan): SpanRow {
  const keys = Object.keys(SPAN_FIELDS) as (keyof SpanRow)[];
  return Object.fromEntries(keys.map((key) => [key, span[key]])) as SpanRow;
}

export function snapshotSource(fetcher: typeof fetch = fetch): DataSource {
  let loaded: Promise<Seed> | undefined;
  const seed = () => {
    // from the site root: the page can be served at any path
    loaded ??= getJson<Seed>(fetcher, "/seed.json").then((s) => {
      if (s.schema_version !== SEED_VERSION) {
        throw new Error(`seed schema_version ${s.schema_version}, expected ${SEED_VERSION}`);
      }
      return s;
    });
    return loaded;
  };
  const entry = async (id: string) => {
    const found = (await seed()).runs.find((e) => e.run.id === id);
    if (!found) throw new Error(`run ${id} not found`);
    return found;
  };
  return {
    async listRuns(limit) {
      const runs = (await seed()).runs.map((e) => e.run);
      runs.sort((a, b) => (a.started_at < b.started_at ? 1 : a.started_at > b.started_at ? -1 : 0));
      return runs.slice(0, limit);
    },
    async getRun(id) {
      const found = await entry(id);
      return { run: found.run, spans: found.spans.map(published) };
    },
    async getSpanBody(runId, spanId) {
      const span = (await entry(runId)).spans.find((s) => s.id === spanId);
      if (!span) throw new Error(`span ${spanId} not found in run ${runId}`);
      return { input: span.input, output: span.output };
    },
  };
}

export function defaultSource(): DataSource {
  return import.meta.env.VITE_DATA === "snapshot" ? snapshotSource() : apiSource();
}
