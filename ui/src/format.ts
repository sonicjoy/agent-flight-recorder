/** Display helpers: numbers and times as the run list and timeline show them. */

export function duration(ms: number | null): string {
  if (ms === null) return "open";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  return `${Math.floor(ms / 60_000)} m ${Math.round((ms % 60_000) / 1000)} s`;
}

export function tokens(input: number | null, output: number | null): string {
  if (input === null && output === null) return "";
  return `${input ?? 0} in / ${output ?? 0} out`;
}

/** Known cost; "≥" when some of it is unpriced, "unpriced" when none of it is known. */
export function cost(value: string | null, unpriced: boolean): string {
  if (value === null) return unpriced ? "unpriced" : "";
  const shown = `$${Number(value).toFixed(4)}`;
  return unpriced ? `≥ ${shown}` : shown;
}

/** Absolute times: a frozen demo snapshot makes "3 days ago" wrong a week later. */
export function when(iso: string): string {
  return iso.replace("T", " ").replace(/\.\d+/, "").replace("+00:00", " UTC");
}

/** Recorded content as plain text: strings as they are, anything else as indented JSON. */
export function content(value: unknown): string {
  if (value === null || value === undefined) return "(empty)";
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}
