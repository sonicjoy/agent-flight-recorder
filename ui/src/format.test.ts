import { describe, expect, it } from "vitest";
import { content, cost, duration, tokens, when } from "./format";

describe("format", () => {
  it.each([
    ["0.0123", false, "$0.0123"],
    ["0.0123", true, "≥ $0.0123"], // part of the cost is known
    [null, true, "unpriced"],
    [null, false, ""], // nothing to price
    ["0.00000003", false, "< $0.0001"], // priced, but too small for four places
    ["0", false, "$0.0000"],
    ["0.00000003", true, "≥ $0.0000"], // a tiny known part, the rest unpriced
  ] as const)("cost(%s, %s) is %s", (value, unpriced, shown) => {
    expect(cost(value, unpriced)).toBe(shown);
  });

  it("shows durations in the unit that reads best", () => {
    expect([duration(null), duration(42.4), duration(1500), duration(125_000)]).toEqual(["open", "42 ms", "1.5 s", "2 m 5 s"]);
    expect([duration(999.4), duration(999.6), duration(59_949), duration(59_950), duration(119_600)]).toEqual(["999 ms", "1.0 s", "59.9 s", "1 m 0 s", "2 m 0 s"]);
  });

  it("shows tokens only when there are some", () => {
    expect([tokens(null, null), tokens(10, null)]).toEqual(["", "10 in / 0 out"]);
  });

  it("shows absolute UTC times", () => {
    expect(when("2026-11-12T09:00:02.500000+00:00")).toBe("2026-11-12 09:00:02 UTC");
  });

  it("shows content as text: strings as they are, the rest as indented JSON", () => {
    expect([content(null), content("<b>x</b>"), content({ a: [1] })]).toEqual(["(empty)", "<b>x</b>", '{\n  "a": [\n    1\n  ]\n}']);
  });
});
