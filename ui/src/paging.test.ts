import { describe, expect, it } from "vitest";
import { snapshotSource } from "./data";
import { filtersOf, hashOf, queryOf } from "./filters";
import type { RunQuery, RunRow } from "./types";

function rng(seed: number): () => number {
  // mulberry32: seeded, so a failure reproduces
  let a = seed;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function run(id: string, started: string, overrides: Partial<RunRow> = {}): Partial<RunRow> {
  return { id, external_id: id, name: id, started_at: started, source: "otel", agent: "triager", state: "ok", ...overrides };
}

function sourceOf(runs: Partial<RunRow>[]) {
  const seed = { schema_version: 1, runs: runs.map((r) => ({ run: r, spans: [], labels: [] })) };
  const fetcher = (async () => new Response(JSON.stringify(seed), { status: 200 })) as typeof fetch;
  return snapshotSource(fetcher);
}

async function walk(source: ReturnType<typeof sourceOf>, query: RunQuery): Promise<string[]> {
  const ids: string[] = [];
  let cursor: string | undefined;
  for (let pages = 0; pages < 1000; pages++) {
    const page = await source.listRuns({ ...query, cursor });
    ids.push(...page.runs.map((r) => r.id));
    if (page.next === null) return ids;
    expect(page.runs.length).toBe(query.limit);
    cursor = page.next;
  }
  throw new Error("paging never ended");
}

// The times the seed writes: Python's isoformat drops a zero fraction, so lengths differ.
const TIMES = [
  "2026-11-12T09:00:00+00:00",
  "2026-11-12T09:00:00.5+00:00",
  "2026-11-12T09:00:00.000001+00:00",
  "2026-11-12T09:00:00.25+00:00",
  "2026-11-12T08:59:59.999999+00:00",
  "2026-11-13T00:00:00+00:00",
];

describe("snapshot paging", () => {
  it("returns every run exactly once, in the unpaged order, for any page size (I1)", async () => {
    const random = rng(10);
    for (let round = 0; round < 40; round++) {
      const count = Math.floor(random() * 25);
      const runs = Array.from({ length: count }, (_, i) => {
        const id = `${Math.floor(random() * 0xffff).toString(16).padStart(4, "0")}-${i}`;
        return run(id, TIMES[Math.floor(random() * TIMES.length)]!);
      });
      const source = sourceOf(runs);
      const all = (await source.listRuns({ limit: 1000 })).runs.map((r) => r.id);
      expect(new Set(all).size).toBe(count);
      for (let limit = 1; limit <= count + 1; limit++) {
        expect(await walk(source, { limit })).toEqual(all);
      }
    }
  });

  it("orders by start time, newest first, then by id, whatever the fraction's length", async () => {
    const source = sourceOf([
      run("b", "2026-11-12T09:00:00+00:00"),
      run("c", "2026-11-12T09:00:00.000001+00:00"),
      run("a", "2026-11-12T09:00:00+00:00"),
      run("d", "2026-11-12T09:00:00.5+00:00"),
    ]);
    expect((await source.listRuns({ limit: 10 })).runs.map((r) => r.id)).toEqual(["d", "c", "a", "b"]);
  });

  it("says there is no next page when the last page is exactly full", async () => {
    const source = sourceOf([run("a", TIMES[0]!), run("b", TIMES[1]!)]);
    const first = await source.listRuns({ limit: 1 });
    expect(first.next).not.toBeNull();
    const second = await source.listRuns({ limit: 1, cursor: first.next! });
    expect(second.runs.map((r) => r.id)).toEqual(["a"]);
    expect(second.next).toBeNull();
  });
});

describe("snapshot filters", () => {
  const runs = [
    run("x1", "2026-11-12T09:00:00+00:00", { agent: "triager", source: "otel", state: "ok" }),
    run("x2", "2026-11-12T10:00:00+00:00", { agent: "triager", source: "otel", state: "error" }),
    run("x3", "2026-11-13T09:00:00+00:00", { agent: null, source: "claude-code", state: "ok" }),
  ];
  const ids = async (query: Omit<RunQuery, "limit">) =>
    (await sourceOf(runs).listRuns({ limit: 10, ...query })).runs.map((r) => r.id);

  it("keeps runs whose agent, source and state equal the filter", async () => {
    expect(await ids({ agent: "triager" })).toEqual(["x2", "x1"]);
    expect(await ids({ source: "claude-code" })).toEqual(["x3"]);
    expect(await ids({ status: "ok" })).toEqual(["x3", "x1"]);
    expect(await ids({ agent: "triager", status: "ok" })).toEqual(["x1"]);
  });

  it("keeps runs started at or after since and before until", async () => {
    expect(await ids({ since: "2026-11-12T10:00:00.000Z" })).toEqual(["x3", "x2"]);
    expect(await ids({ until: "2026-11-12T10:00:00.000Z" })).toEqual(["x1"]);
  });

  it("pages through a filtered list exactly (I2)", async () => {
    const source = sourceOf(runs);
    expect(await walk(source, { limit: 1, status: "ok" })).toEqual(["x3", "x1"]);
  });
});

describe("filters in the hash", () => {
  it("round-trips through the URL hash, dropping empty and unknown values", () => {
    const filters = { agent: "issue triager", source: "otel", status: "error", from: "2026-11-12", to: "2026-11-13", cursor: "c&1" };
    expect(filtersOf(hashOf(filters))).toEqual(filters);
    expect(hashOf({})).toBe("#/");
    expect(hashOf({ agent: "" })).toBe("#/");
    expect(filtersOf("#/?agent=&bogus=1&status=nope&from=12/11/2026")).toEqual({});
    expect(filtersOf("")).toEqual({});
    expect(filtersOf("#/runs/abc")).toEqual({});
  });

  it("asks for runs from local midnight of the first day to local midnight after the last", () => {
    const query = queryOf({ from: "2026-11-12", to: "2026-11-13", agent: "a" }, 50);
    expect(query).toEqual({
      limit: 50,
      agent: "a",
      since: new Date(2026, 10, 12).toISOString(),
      until: new Date(2026, 10, 14).toISOString(),
    });
    expect(queryOf({}, 100)).toEqual({ limit: 100 });
  });
});
