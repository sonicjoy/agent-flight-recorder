#!/usr/bin/env bash
# The README's quickstart, run from a clean checkout in CI (#30, docs/designs/quickstart.md §3):
# the two commands, then the UI must serve every run in demo/seed.json. Times each phase.
#
# It ends with `docker compose down -v`, which deletes its volumes, so it refuses to run
# outside CI and uses its own project name: it can never touch a developer's afr-db or afr-home.
set -euo pipefail

if [ "${CI:-}" != "true" ]; then
  echo "quickstart_check.sh runs only in CI (CI=true): it deletes its compose volumes at the end." >&2
  exit 2
fi
export COMPOSE_PROJECT_NAME=afr-quickstart

UP="docker compose up -d --build"
SEED="docker compose run --rm --build seed"
UI="http://127.0.0.1:8080"
SUMMARY="${GITHUB_STEP_SUMMARY:-/dev/null}" # also printed to the log, which `gh` can read

# The README's Quickstart must give exactly the commands this script runs.
quickstart=$(awk '/^## /{inside = ($0 == "## Quickstart")} inside' README.md)
commands=$(printf '%s\n' "$quickstart" | grep '^docker compose' || true)
if [ "$commands" != "$(printf '%s\n%s' "$UP" "$SEED")" ]; then
  printf 'README.md'"'"'s Quickstart must run exactly:\n  %s\n  %s\nIt has:\n%s\n' \
    "$UP" "$SEED" "$commands" >&2
  exit 1
fi

failed() {
  echo "::group::docker compose ps"; docker compose ps -a || true; echo "::endgroup::"
  echo "::group::docker compose logs"; docker compose logs --no-color || true; echo "::endgroup::"
}
trap 'status=$?; [ "$status" -ne 0 ] && failed; docker compose down -v --remove-orphans >/dev/null 2>&1 || true; exit "$status"' EXIT

clock() { date +%s; }
start=$(clock)

# A registry hiccup shouldn't fail a PR: pull the base images with one retry.
docker compose pull --ignore-buildable --quiet || { sleep 30; docker compose pull --ignore-buildable --quiet; }
pulled=$(clock)

$UP
up=$(clock)

$SEED
seeded=$(clock)

expected=$(jq '.runs | length' demo/seed.json)
deadline=$((seeded + 120))
until [ "$(curl -fsS "$UI/v1/runs?limit=$expected" 2>/dev/null | jq '.runs | length' 2>/dev/null || echo 0)" = "$expected" ]; do
  if [ "$(clock)" -ge "$deadline" ]; then
    echo "the UI didn't serve $expected runs within 120 s" >&2
    exit 1
  fi
  sleep 2
done
served=$(clock)
curl -fsS -o /dev/null "$UI/"

again=$($SEED)
echo "$again"
case "$again" in
  *"already loaded"*) ;;
  *) echo "a second seed didn't report \"already loaded\"" >&2; exit 1 ;;
esac

{
  echo "### Quickstart from a clean checkout"
  echo ""
  echo "| Phase | Seconds |"
  echo "|---|---|"
  echo "| Pull base images | $((pulled - start)) |"
  echo "| \`$UP\` | $((up - pulled)) |"
  echo "| \`$SEED\` | $((seeded - up)) |"
  echo "| UI serving all $expected runs | $((served - seeded)) |"
  echo "| **Total** | **$((served - start))** |"
  echo ""
  echo "Runner: $(nproc) cores, $(date -u +%Y-%m-%d)."
} | tee -a "$SUMMARY"

# Checked last, so the run that measures the time still writes it to the summary above.
if grep -q 'TIME_LINE' README.md; then
  echo "README.md still holds the TIME_LINE placeholder: put the measured time there" >&2
  exit 1
fi
