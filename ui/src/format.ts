/** Display helpers: numbers and times as the run list and timeline show them. */

export function duration(ms: number | null): string {
  if (ms === null) return "open";
  if (Math.round(ms) < 1000) return `${Math.round(ms)} ms`; // 999.6 ms reads "1.0 s"
  if (ms < 59_950) return `${(ms / 1000).toFixed(1)} s`;
  const seconds = Math.round(ms / 1000); // round once, so 119.6 s reads "2 m 0 s", not "1 m 60 s"
  return `${Math.floor(seconds / 60)} m ${seconds % 60} s`;
}

export function tokens(input: number | null, output: number | null): string {
  if (input === null && output === null) return "";
  return `${input ?? 0} in / ${output ?? 0} out`;
}

/** Known cost; "≥" when some of it is unpriced, "unpriced" when none of it is known. */
export function cost(value: string | null, unpriced: boolean): string {
  if (value === null) return unpriced ? "unpriced" : "";
  const amount = Number(value);
  if (amount > 0 && amount < 0.0001) return unpriced ? "≥ $0.0000" : "< $0.0001";
  const shown = `$${amount.toFixed(4)}`;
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
