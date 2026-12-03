import type { RunDetail, RunPage, RunQuery, RunRow, SpanBody, SpanRow } from "./types";

/** Where the app's data comes from: the read API, or the committed demo seed. Nothing else
 *  in the app knows which (docs/designs/replay-ui.md §4). */
export type DataSource = {
  listRuns(query: RunQuery): Promise<RunPage>;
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
    async listRuns(query) {
      const params = new URLSearchParams();
      for (const [key, value] of Object.entries(query)) {
        if (value !== undefined && value !== "") params.set(key, String(value));
      }
      const { runs, next } = await getJson<RunPage>(fetcher, `/v1/runs?${params}`);
      return { runs, next };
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

/** A start time as a string that sorts as the time does: the seed's times are all UTC
 *  (`+00:00`), but Python drops a zero fraction, so `09:00:00` and `09:00:00.5` differ in
 *  length. Padding the fraction to six digits makes plain string order right. */
function instant(iso: string): string {
  return iso.replace(/(T\d{2}:\d{2}:\d{2})(?:\.(\d+))?/, (_, time: string, fraction?: string) =>
    `${time}.${(fraction ?? "").padEnd(6, "0")}`,
  );
}

/** The API's order (`find_runs`): newest start first, then id ascending. */
function newestFirst(a: RunRow, b: RunRow): number {
  const [x, y] = [instant(a.started_at), instant(b.started_at)];
  if (x !== y) return x < y ? 1 : -1;
  return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
}

type Position = { at: string; id: string };

function cursorOf(run: RunRow): string {
  return JSON.stringify([instant(run.started_at), run.id]);
}

function position(cursor: string): Position {
  try {
    const [at, id] = JSON.parse(cursor) as unknown[];
    if (typeof at === "string" && typeof id === "string") return { at, id };
  } catch {
    // fall through
  }
  throw new Error(`cursor ${cursor}: not one this list gave`);
}

/** After the cursor's run in `newestFirst` order: the API's `started_at < t OR (started_at = t AND id > i)`. */
function later(run: RunRow, after: Position): boolean {
  const at = instant(run.started_at);
  return at < after.at || (at === after.at && run.id > after.id);
}

function matches(run: RunRow, query: RunQuery): boolean {
  const started = Date.parse(run.started_at);
  return (
    (!query.agent || run.agent === query.agent) &&
    (!query.source || run.source === query.source) &&
    (!query.status || run.state === query.status) &&
    (!query.since || started >= Date.parse(query.since)) &&
    (!query.until || started < Date.parse(query.until))
  );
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
    async listRuns(query) {
      const after = query.cursor === undefined ? null : position(query.cursor);
      const runs = (await seed()).runs
        .map((e) => e.run)
        .filter((run) => matches(run, query) && (after === null || later(run, after)))
        .sort(newestFirst);
      const page = runs.slice(0, query.limit);
      const last = page.at(-1);
      return { runs: page, next: runs.length > query.limit && last ? cursorOf(last) : null };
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
