import type { RunQuery } from "./types";

/** The run list's filters and page, kept in the URL hash (`#/?agent=...`), so the back
 *  button, a reload and a shared link keep them. No router library (design, Non-Goals). */
export type Filters = {
  agent?: string;
  source?: string;
  status?: string;
  /** First and last day, `YYYY-MM-DD`, both included, in the browser's time zone. */
  from?: string;
  to?: string;
  cursor?: string;
};

/** A run's state as the API filters on it (`RUN_STATES` in store/read.py). */
export const RUN_STATES = ["ok", "error", "unset", "running", "unfinished"] as const;

const KEYS = ["agent", "source", "status", "from", "to", "cursor"] as const;
const DAY = /^\d{4}-\d{2}-\d{2}$/;

function valid(key: (typeof KEYS)[number], value: string): boolean {
  if (!value) return false;
  if (key === "status") return (RUN_STATES as readonly string[]).includes(value);
  if (key === "from" || key === "to") return DAY.test(value) && localDay(value, 0) !== null;
  return true;
}

export function filtersOf(hash: string): Filters {
  const match = /^#\/\?(.*)$/.exec(hash);
  if (!match) return {};
  const params = new URLSearchParams(match[1]);
  const found: Filters = {};
  for (const key of KEYS) {
    const value = params.get(key);
    if (value !== null && valid(key, value)) found[key] = value;
  }
  return found;
}

export function hashOf(filters: Filters): string {
  const params = new URLSearchParams();
  for (const key of KEYS) {
    const value = filters[key];
    if (value) params.set(key, value);
  }
  const query = params.toString();
  return query ? `#/?${query}` : "#/";
}

/** Local midnight of `day` plus `add` days, as an ISO time; null for a day that doesn't exist. */
function localDay(day: string, add: number): string | null {
  const [year, month, date] = day.split("-").map(Number) as [number, number, number];
  const at = new Date(year, month - 1, date);
  if (at.getFullYear() !== year || at.getMonth() !== month - 1 || at.getDate() !== date) return null;
  at.setDate(at.getDate() + add);
  return at.toISOString();
}

export function queryOf(filters: Filters, limit: number): RunQuery {
  const query: RunQuery = { limit };
  if (filters.agent) query.agent = filters.agent;
  if (filters.source) query.source = filters.source;
  if (filters.status) query.status = filters.status;
  const since = filters.from && localDay(filters.from, 0);
  const until = filters.to && localDay(filters.to, 1);
  if (since) query.since = since;
  if (until) query.until = until;
  if (filters.cursor) query.cursor = filters.cursor;
  return query;
}
