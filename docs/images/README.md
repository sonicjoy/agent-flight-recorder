# How the images were made

## Screenshots

`run-list.png`, `claude-code-run.png` and `failed-run.png` are headless-Chrome screenshots (1440x900) of the [public demo](https://replay-ui-production.up.railway.app/), taken on 3 December 2026. The demo shows only the committed seed, `demo/seed.json`.

## demo.gif

Built on 4 December 2026 from captured command output and one screenshot of the replay UI. It is a sequence of still frames, not a screen recording. Every output line comes from a real run, with long lines cut at the frame's edge. Some lines are left out, among them every line that shows a local path; larger gaps are marked `…`. The `$` command lines are shortened: the triager's output-folder flag is left out, and `exit 1` in the last frame is the command's exit code, which the frame adds.

The setup was a throwaway compose stack (`docker compose -p afr-review`, on shifted ports, so the host ports differ from the quickstart's), loaded with `demo/seed.json`.

1. **Record:** one live `triager run --issue 2` on `openai:gpt-6-luna`, recorded over OTLP/HTTP. The triager's own cost line says "unpriced" because its pinned copy of afr predates that model's price; the recorder priced the run at $0.0020.
2. **Replay:** the replay UI showing that run.
3. **Group and draft:** one live `afr analyse --agent issue-triager --attr triager.grade=wrong` against the same store. Groups 2 and 3 come from the new run, and group 1 from the seed's two error runs. No group was kept, so no case file was written. `afr analyse` refuses to run without a terminal, so it ran through a wrapper that replaced only that check, as the tests do, with the answer piped in.
4. **Guard:** `afr eval grade --suite triager`, the command the triager's CI runs, on a scratch copy of the triager's golden suite. Case 5's saved answer was given an extra label by hand. Unchanged, the suite grades with exit 0, since its 12 failing cases are already in the baseline. With the planted change, it exits 1 and names `5 labels` as the regression. CI grades the saved answers and calls no model, so the edit stands in for a commit of worse answers.
