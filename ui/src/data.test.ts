import { describe, expect, it } from "vitest";
import { apiSource, snapshotSource } from "./data";

type Call = string;

function fakeFetch(routes: Record<string, unknown>, calls: Call[] = []): typeof fetch {
  return (async (input: RequestInfo | URL) => {
    const url = String(input);
    calls.push(url);
    if (!(url in routes)) return new Response("{}", { status: 404 });
    return new Response(JSON.stringify(routes[url]), { status: 200 });
  }) as typeof fetch;
}

const run = (id: string, started: string) => ({ id, external_id: id, started_at: started, name: id });
const seedSpan = (id: string) => ({
  id, parent_id: null, depth: 0, kind: "llm", name: id, offset_ms: 0, duration_ms: 1,
  external_id: `ext-${id}`, parent_external_id: null, usage: { fast: true }, input: `in ${id}`, output: `out ${id}`,
});
const seed = {
  schema_version: 1,
  exported_at: "2026-12-01T00:00:00+00:00",
  runs: [
    { run: run("b", "2026-11-12T10:00:00+00:00"), spans: [seedSpan("b1")], labels: [] },
    { run: run("a", "2026-11-12T09:00:00+00:00"), spans: [seedSpan("a1"), seedSpan("a2")], labels: [] },
  ],
};

describe("snapshotSource", () => {
  it("lists the seed's runs newest first, up to the limit, fetching the seed once", async () => {
    const calls: Call[] = [];
    const source = snapshotSource(fakeFetch({ "/seed.json": seed }, calls));
    expect((await source.listRuns({ limit: 100 })).runs.map((r) => r.id)).toEqual(["b", "a"]);
    expect((await source.listRuns({ limit: 1 })).runs.map((r) => r.id)).toEqual(["b"]);
    expect(calls).toEqual(["/seed.json"]);
  });

  it("gives a run's spans without the seed-only fields", async () => {
    const detail = await snapshotSource(fakeFetch({ "/seed.json": seed })).getRun("a");
    expect(detail.run.id).toBe("a");
    expect(detail.spans.map((s) => s.id)).toEqual(["a1", "a2"]);
    for (const key of ["external_id", "parent_external_id", "usage", "input", "output"]) {
      expect(detail.spans[0]).not.toHaveProperty(key);
    }
  });

  it("gives a span's body, and refuses a span of another run", async () => {
    const source = snapshotSource(fakeFetch({ "/seed.json": seed }));
    expect(await source.getSpanBody("a", "a2")).toEqual({ input: "in a2", output: "out a2" });
    await expect(source.getSpanBody("b", "a2")).rejects.toThrow(/not found/);
    await expect(source.getRun("zzz")).rejects.toThrow(/not found/);
  });

  it("refuses a seed of another version", async () => {
    const source = snapshotSource(fakeFetch({ "/seed.json": { ...seed, schema_version: 2 } }));
    await expect(source.listRuns({ limit: 10 })).rejects.toThrow(/version/);
  });
});

describe("apiSource", () => {
  it("asks the read API", async () => {
    const calls: Call[] = [];
    const source = apiSource(
      fakeFetch(
        {
          "/v1/runs?limit=7": { schema_version: 1, runs: [run("x", "2026-11-12T09:00:00+00:00")], next: null },
          "/v1/runs/x": { schema_version: 1, run: run("x", "t"), spans: [] },
          "/v1/runs/x/spans/s%2F1": { schema_version: 1, input: 1, output: 2 },
        },
        calls,
      ),
    );
    expect(await source.listRuns({ limit: 7 })).toEqual({ runs: [run("x", "2026-11-12T09:00:00+00:00")], next: null });
    expect((await source.getRun("x")).spans).toEqual([]);
    expect(await source.getSpanBody("x", "s/1")).toEqual({ input: 1, output: 2 });
  });

  it("sends the filters and the cursor, encoded, and gives the next cursor back", async () => {
    const url = "/v1/runs?limit=5&agent=issue+triager&source=otel&status=error&since=2026-11-12T00%3A00%3A00.000Z&until=2026-11-13T00%3A00%3A00.000Z&cursor=a%2Bb%3D";
    const source = apiSource(fakeFetch({ [url]: { schema_version: 1, runs: [], next: "c2" } }));
    const page = await source.listRuns({
      limit: 5, agent: "issue triager", source: "otel", status: "error",
      since: "2026-11-12T00:00:00.000Z", until: "2026-11-13T00:00:00.000Z", cursor: "a+b=",
    });
    expect(page).toEqual({ runs: [], next: "c2" });
  });

  it("says which request failed and how", async () => {
    await expect(apiSource(fakeFetch({})).getRun("gone")).rejects.toThrow("/v1/runs/gone: 404");
  });
});
