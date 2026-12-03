import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "./App";
import type { DataSource } from "./data";
import { RunList } from "./RunList";
import { RunView } from "./RunView";
import type { RunQuery, RunRow, SpanBody, SpanRow } from "./types";

afterEach(cleanup);

function runRow(overrides: Partial<RunRow> = {}): RunRow {
  return {
    id: "r1", external_id: "trace-1", source: "otel", agent: "issue-triager",
    name: "triage sonicjoy/agent-flight-recorder#7", state: "ok",
    started_at: "2026-11-12T09:00:00+00:00", ended_at: "2026-11-12T09:00:09+00:00",
    duration_ms: 9000, input_tokens: 2000, output_tokens: 300, cost_usd: "0.0123",
    unpriced: false, grades: { "triager.grade": "wrong" },
    failure_modes: [{ failure_mode: "extra-label", source: "human" }],
    ...overrides,
  };
}

function spanRow(n: number, overrides: Partial<SpanRow> = {}): SpanRow {
  return {
    id: `s${n}`, parent_id: n === 0 ? null : "s0", depth: n === 0 ? 0 : 1,
    kind: n === 0 ? "agent" : "llm", name: `span ${n}`, model: null, status: "ok", error: null,
    started_at: "2026-11-12T09:00:00+00:00", ended_at: "2026-11-12T09:00:01+00:00",
    offset_ms: n, duration_ms: 100, input_tokens: 10, output_tokens: 5, cost_usd: "0.001",
    unpriced: false, ...overrides,
  };
}

function fakeSource(spans: SpanRow[], bodies: Record<string, SpanBody> = {}): DataSource {
  return {
    listRuns: async () => ({ runs: [runRow(), runRow({ id: "r2", name: "second", unpriced: true, cost_usd: null })], next: null }),
    getRun: async () => ({ run: runRow(), spans }),
    getSpanBody: async (_run, span) => bodies[span] ?? { input: null, output: null },
  };
}

describe("RunList", () => {
  it("lists runs with their state, cost and failure modes, each linking to its view", async () => {
    render(<RunList source={fakeSource([])} filters={{}} />);
    const link = await screen.findByRole("link", { name: /agent-flight-recorder#7/ });
    expect(link.getAttribute("href")).toBe("#/runs/r1");
    expect(screen.getByText("$0.0123")).toBeTruthy();
    expect(screen.getByText("unpriced")).toBeTruthy();
    expect(screen.getAllByText(/extra-label/).length).toBeGreaterThan(0);
  });
});

describe("RunView", () => {
  it("draws a row per span, marks errors, and opens a span's body as text", async () => {
    const spans = [
      spanRow(0),
      spanRow(1, { status: "error", error: "TimeoutError: 30s", name: "search_issues", kind: "tool" }),
      spanRow(2, { name: "chat" }),
    ];
    const bodies = { s2: { input: { messages: ["hi"] }, output: "<script>alert(1)</script><b>x</b>" } };
    render(<RunView source={fakeSource(spans, bodies)} id="r1" />);
    const rows = await screen.findAllByRole("row", { name: /span|search|chat/ });
    expect(rows).toHaveLength(3);
    expect(rows[1]?.getAttribute("data-status")).toBe("error");

    fireEvent.click(screen.getByRole("row", { name: /chat/ }));
    const panel = await screen.findByRole("region", { name: /span details/i });
    await waitFor(() => expect(within(panel).getByText(/<script>alert\(1\)<\/script>/)).toBeTruthy());
    expect(panel.querySelector("script")).toBeNull();
    expect(panel.querySelector("b")).toBeNull();
    expect(within(panel).getByText(/"messages"/)).toBeTruthy(); // an object, as indented JSON
  });

  it("shows the first 500 rows until asked for all", async () => {
    const spans = Array.from({ length: 620 }, (_, n) => spanRow(n));
    render(<RunView source={fakeSource(spans)} id="r1" />);
    await waitFor(() => expect(screen.getAllByRole("row", { name: /span/ })).toHaveLength(500));
    fireEvent.click(screen.getByRole("button", { name: /show all 620/i }));
    expect(screen.getAllByRole("row", { name: /span/ })).toHaveLength(620);
  });

  it("says so when a run has no spans", async () => {
    render(<RunView source={fakeSource([])} id="r1" />);
    expect(await screen.findByText("no spans")).toBeTruthy();
  });
});

describe("fixes from review", () => {
  it("shows a span's model on its row", async () => {
    render(<RunView source={fakeSource([spanRow(1, { model: "anthropic:claude-opus-5-5" })])} id="r1" />);
    expect(await screen.findByText(/anthropic:claude-opus-5-5/)).toBeTruthy();
  });

  it("clears a failed run's error when another run opens", async () => {
    const source: DataSource = {
      ...fakeSource([spanRow(0)]),
      getRun: async (id) => {
        if (id === "bad") throw new Error("gone");
        return { run: runRow(), spans: [spanRow(0)] };
      },
    };
    const { rerender } = render(<RunView source={source} id="bad" />);
    expect(await screen.findByText(/gone/)).toBeTruthy();
    rerender(<RunView source={source} id="r1" />);
    expect(await screen.findByRole("row", { name: /span 0/ })).toBeTruthy();
    expect(screen.queryByText(/gone/)).toBeNull();
  });

  it("shows a run's source beside its agent", async () => {
    render(<RunList source={fakeSource([])} />);
    expect((await screen.findAllByText(/\(otel\)/)).length).toBeGreaterThan(0);
  });

  it("keys failure modes so the same mode twice renders without a React warning", async () => {
    const errors: unknown[] = [];
    const original = console.error;
    console.error = (...args: unknown[]) => errors.push(args);
    try {
      const twice = [
        { failure_mode: "wrong-label", source: "human" },
        { failure_mode: "wrong-label", source: "human" },
      ];
      const source: DataSource = {
        ...fakeSource([spanRow(0)]),
        getRun: async () => ({ run: runRow({ failure_modes: twice }), spans: [spanRow(0)] }),
      };
      render(<RunView source={source} id="r1" />);
      expect((await screen.findAllByText("wrong-label")).length).toBe(2);
    } finally {
      console.error = original;
    }
    expect(errors.filter((e) => String(e).includes("same key"))).toEqual([]);
  });


  it("survives a malformed escape in the URL", async () => {
    window.location.hash = "#/runs/%E0%A4%A";
    render(<App source={{ ...fakeSource([]), getRun: async (id) => { throw new Error(`run ${id} not found`); } }} demo={false} />);
    expect(await screen.findByText(/not found/)).toBeTruthy();
    window.location.hash = "";
  });
});

describe("filters and paging", () => {
  function recording(next: string | null) {
    const asked: RunQuery[] = [];
    const source: DataSource = {
      ...fakeSource([]),
      listRuns: async (query) => {
        asked.push(query);
        return { runs: [runRow()], next };
      },
    };
    return { source, asked };
  }

  it("asks for the runs the hash's filters name", async () => {
    const { source, asked } = recording(null);
    render(<RunList source={source} filters={{ agent: "triager", status: "error", cursor: "c1" }} />);
    await screen.findByRole("link", { name: /agent-flight-recorder#7/ });
    expect(asked).toEqual([{ limit: 100, agent: "triager", status: "error", cursor: "c1" }]);
  });

  it("puts the chosen filters in the hash, starting from the newest page", async () => {
    window.location.hash = "#/?cursor=old";
    const { source } = recording(null);
    render(<RunList source={source} filters={{ cursor: "old" }} />);
    await screen.findByRole("link", { name: /agent-flight-recorder#7/ });
    fireEvent.change(screen.getByLabelText("Agent"), { target: { value: "issue-triager" } });
    fireEvent.change(screen.getByLabelText("State"), { target: { value: "error" } });
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-11-12" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect(window.location.hash).toBe("#/?agent=issue-triager&status=error&from=2026-11-12");
    window.location.hash = "";
  });

  it("links to older runs when there are more, and back to the newest from a later page", async () => {
    const { source } = recording("next-1");
    render(<RunList source={source} filters={{ agent: "a" }} />);
    const older = await screen.findByRole("link", { name: /older runs/i });
    expect(older.getAttribute("href")).toBe("#/?agent=a&cursor=next-1");
    expect(screen.queryByRole("link", { name: /newest runs/i })).toBeNull();
    cleanup();
    render(<RunList source={recording(null).source} filters={{ agent: "a", cursor: "next-1" }} />);
    const newest = await screen.findByRole("link", { name: /newest runs/i });
    expect(newest.getAttribute("href")).toBe("#/?agent=a");
    expect(screen.queryByRole("link", { name: /older runs/i })).toBeNull();
  });

  it("says when no run matches the filters", async () => {
    const none: DataSource = { ...fakeSource([]), listRuns: async () => ({ runs: [], next: null }) };
    render(<RunList source={none} filters={{ agent: "nobody" }} />);
    expect(await screen.findByText(/no runs match/i)).toBeTruthy();
    expect(screen.getByRole("link", { name: /clear filters/i }).getAttribute("href")).toBe("#/");
  });

  it("says a page reached by a cursor is empty, and links back to the newest", async () => {
    const none: DataSource = { ...fakeSource([]), listRuns: async () => ({ runs: [], next: null }) };
    render(<RunList source={none} filters={{ cursor: "stale" }} />);
    expect(await screen.findByText(/no runs on this page/i)).toBeTruthy();
    expect(screen.getByRole("link", { name: /newest runs/i }).getAttribute("href")).toBe("#/");
  });

  it("follows the hash: the app lists with the filters it names", async () => {
    window.location.hash = "#/?source=claude-code";
    const { source, asked } = recording(null);
    render(<App source={source} demo={false} />);
    await screen.findByRole("link", { name: /agent-flight-recorder#7/ });
    expect(asked.at(-1)).toEqual({ limit: 100, source: "claude-code" });
    window.location.hash = "#/?source=otel";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
    await waitFor(() => expect(asked.at(-1)).toEqual({ limit: 100, source: "otel" }));
    window.location.hash = "";
  });
});

describe("App", () => {
  it("shows the demo banner in snapshot mode only", async () => {
    const { unmount } = render(<App source={fakeSource([])} demo />);
    expect(await screen.findByText(/recorded demo runs/i)).toBeTruthy();
    unmount();
    render(<App source={fakeSource([])} demo={false} />);
    await screen.findByRole("link", { name: /agent-flight-recorder#7/ });
    expect(screen.queryByText(/recorded demo runs/i)).toBeNull();
  });

  it("opens a run from its hash route", async () => {
    window.location.hash = "#/runs/r1";
    render(<App source={fakeSource([spanRow(0)])} demo={false} />);
    expect(await screen.findByRole("row", { name: /span 0/ })).toBeTruthy();
    window.location.hash = "";
  });
});
