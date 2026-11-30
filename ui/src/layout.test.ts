import { describe, expect, it } from "vitest";
import { layout, MAX_INDENT } from "./layout";
import type { SpanRow } from "./types";

function span(overrides: Partial<SpanRow>): SpanRow {
  return {
    id: "s",
    parent_id: null,
    depth: 0,
    kind: "llm",
    name: "chat",
    model: null,
    status: "ok",
    error: null,
    started_at: "2026-11-12T09:00:00+00:00",
    ended_at: "2026-11-12T09:00:01+00:00",
    offset_ms: 0,
    duration_ms: 1000,
    input_tokens: null,
    output_tokens: null,
    cost_usd: null,
    unpriced: false,
    ...overrides,
  };
}

const open = (offset: number, depth = 0) =>
  span({ offset_ms: offset, duration_ms: null, ended_at: null, depth });

describe("layout", () => {
  it("places bars as fractions of an axis from 0 to the latest end plus 1 ms", () => {
    const bars = layout([span({ offset_ms: 0, duration_ms: 999 }), span({ offset_ms: 499, duration_ms: 500, depth: 1 })]);
    expect(bars).toEqual([
      { left: 0, width: 999 / 1000, open: false, indent: 0 },
      { left: 499 / 1000, width: 500 / 1000, open: false, indent: 1 },
    ]);
  });

  it("runs an open span to the axis end, counting its start as its end", () => {
    const bars = layout([span({ offset_ms: 0, duration_ms: 100 }), open(300)]);
    expect(bars[1]).toEqual({ left: 300 / 301, width: 1 / 301, open: true, indent: 0 });
  });

  it("handles a run whose spans are all open", () => {
    const bars = layout([open(0), open(40, 1)]);
    expect(bars.map((b) => b.left + b.width)).toEqual([1, 1]);
    expect(bars.every((b) => b.open)).toBe(true);
  });

  it("gives a zero-length span a zero width, for the renderer's minimum to widen", () => {
    expect(layout([span({ offset_ms: 0, duration_ms: 0 })])).toEqual([{ left: 0, width: 0, open: false, indent: 0 }]);
  });

  it("stops the indent growing at the maximum depth", () => {
    expect(layout([span({ depth: 4000 })])[0]?.indent).toBe(MAX_INDENT);
  });

  it("has no bars for no spans", () => {
    expect(layout([])).toEqual([]);
  });
});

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

describe("layout properties", () => {
  it("keeps every bar inside the axis, open spans reaching its end, and nothing NaN", () => {
    const random = rng(29);
    for (let round = 0; round < 500; round++) {
      const spans: SpanRow[] = [];
      const size = 1 + Math.floor(random() * 30);
      for (let i = 0; i < size; i++) {
        const offset = Math.floor(random() * 5000) + (random() < 0.3 ? random() : 0);
        const isOpen = random() < 0.2;
        const duration = random() < 0.1 ? 0 : Math.floor(random() * 3000);
        spans.push(
          isOpen
            ? open(offset, Math.floor(random() * 20))
            : span({ offset_ms: offset, duration_ms: duration, depth: Math.floor(random() * 20) }),
        );
      }
      if (random() < 0.5) spans[0] = span({ ...spans[0], offset_ms: 0 });
      const bars = layout(spans);
      expect(bars).toHaveLength(spans.length);
      bars.forEach((bar, i) => {
        const where = JSON.stringify({ round, i, span: spans[i], bar });
        for (const value of [bar.left, bar.width]) expect(Number.isFinite(value), where).toBe(true);
        expect(bar.left, where).toBeGreaterThanOrEqual(0);
        expect(bar.width, where).toBeGreaterThanOrEqual(0);
        expect(bar.left + bar.width, where).toBeLessThanOrEqual(1 + 1e-9);
        if (bar.open) expect(bar.left + bar.width, where).toBeCloseTo(1, 9);
        expect(bar.indent, where).toBe(Math.min(spans[i]?.depth ?? 0, MAX_INDENT));
      });
    }
  });
});

describe("layout at scale", () => {
  it("handles a 200,000-span session without overflowing the stack", () => {
    const spans = Array.from({ length: 200_000 }, (_, i) => span({ offset_ms: i, duration_ms: 1 }));
    const bars = layout(spans);
    expect(bars).toHaveLength(200_000);
    expect(bars[199_999]?.left).toBeCloseTo(199_999 / 200_001, 9);
  });
});
