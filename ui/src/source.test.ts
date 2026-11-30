// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

// Recorded content is untrusted (it quotes public issues and tool output): the app renders
// it as text only (docs/designs/replay-ui.md §4). This fails on any way around that.
const SRC = fileURLToPath(new URL(".", import.meta.url));
const FORBIDDEN = [/dangerouslySetInnerHTML/, /\.innerHTML\s*=/, /from\s+["'](react-)?markdown/, /marked|remark|rehype/];

describe("the app's source", () => {
  const files = readdirSync(SRC).filter((f) => /\.(ts|tsx)$/.test(f) && !f.endsWith(".test.ts") && !f.endsWith(".test.tsx"));

  it("has files to check", () => {
    expect(files.length).toBeGreaterThan(4);
  });

  it.each(files)("%s renders no raw HTML and no markdown", (file) => {
    const text = readFileSync(join(SRC, file), "utf-8");
    for (const pattern of FORBIDDEN) expect(text, `${file}: ${pattern}`).not.toMatch(pattern);
  });
});
