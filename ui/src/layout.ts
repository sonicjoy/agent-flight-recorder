import type { SpanRow } from "./types";

/** Past this depth rows stop indenting further; the depth is shown as a number instead. */
export const MAX_INDENT = 12;

export type Bar = {
  /** Where the bar starts and how long it is, as fractions of the axis (0 to 1). */
  left: number;
  width: number;
  /** The span has no end yet: drawn to the axis end, hatched. */
  open: boolean;
  indent: number;
};

/**
 * Bar positions for a run's spans, in the order given (docs/designs/replay-ui.md §4).
 *
 * The axis runs from 0 (the run's earliest span start: offsets count from it) to the latest
 * end over all spans, counting an open span's start as its end, plus 1 ms, so a child that
 * starts before its parent, an all-open run, or a zero-length run all still fit. The 2 px
 * minimum width is the renderer's job.
 */
export function layout(spans: SpanRow[]): Bar[] {
  if (spans.length === 0) return [];
  // a loop, not Math.max(...spans): spreading 150,000 arguments overflows the stack
  let end = 0;
  for (const s of spans) end = Math.max(end, s.offset_ms + (s.duration_ms ?? 0));
  end += 1;
  return spans.map((s) => {
    const open = s.duration_ms === null;
    const length = open ? end - s.offset_ms : s.duration_ms ?? 0;
    return {
      left: s.offset_ms / end,
      width: length / end,
      open,
      indent: Math.min(s.depth, MAX_INDENT),
    };
  });
}
