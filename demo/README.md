# Demo data

`seed.json` holds the demo runs the public replay UI shows and `afr seed` (#30) loads: about
20 issue-triager runs and one Claude Code session recorded for the demo. It is published, so
it carries only the published fields ([docs/designs/replay-ui.md](../docs/designs/replay-ui.md) §1),
plus what `record_run` needs to load it.

To export it again (it reads your store read-only and refuses to write a leak):

```powershell
uv run python scripts/demo_seed.py export --run <id> --run <id> ...
```

The export needs `.denylist` here: your own identifiers, one per line (full name, user names,
host names, email addresses). It is git-ignored and never leaves your machine.
