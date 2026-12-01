#!/usr/bin/env bash
# Check a built replay UI image (#29, docs/designs/replay-ui.md §6). CI runs this for both modes.
#   scripts/check_ui_image.sh compose afr-ui:compose   the app, and /v1/* reaching a stub API
#   scripts/check_ui_image.sh demo    afr-ui:demo      the app and seed.json, nothing proxied
set -euo pipefail

mode=$1
image=$2
# The repo's Python base image (pinned in the root Dockerfile), as a stub upstream.
stub_image=python:3.12.15-slim-bookworm@sha256:6a0e06f5ba0b373d051aabd3fffb9b873f27f9a2a3a14bcbe37dee6f0e3bbc70
net=afr-ui-check-$$
port=18080
failures=0

cleanup() {
  docker rm -f "$net-ui" "$net-stub" >/dev/null 2>&1 || true
  docker network rm "$net" >/dev/null 2>&1 || true
}
trap cleanup EXIT

check() {  # name, expected status, path, [header that must be present]
  local name=$1 want=$2 path=$3 header=${4:-}
  local got headers
  headers=$(curl -s -D - -o /dev/null "http://127.0.0.1:$port$path" || true)
  got=$(printf '%s' "$headers" | head -1 | awk '{print $2}')
  if [[ "$got" != "$want" ]]; then
    echo "FAIL $name: $path answered $got, expected $want"; failures=$((failures + 1)); return
  fi
  if [[ -n "$header" ]] && ! printf '%s' "$headers" | grep -qi "^$header"; then
    echo "FAIL $name: $path has no '$header' header"; failures=$((failures + 1)); return
  fi
  echo "ok   $name"
}

docker network create "$net" >/dev/null
if [[ "$mode" == compose ]]; then
  docker run -d --name "$net-stub" --network "$net" "$stub_image" \
    python -c "import http.server as h
class S(h.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header('Content-Type','application/json'); self.end_headers()
        self.wfile.write(b'{\"stub\": true, \"host\": \"' + self.headers['Host'].encode() + b'\"}')
h.HTTPServer(('0.0.0.0', 4318), S).serve_forever()" >/dev/null
  docker run -d --name "$net-ui" --network "$net" -e API_UPSTREAM="$net-stub:4318" \
    -p "127.0.0.1:$port:8080" "$image" >/dev/null
else
  docker run -d --name "$net-ui" --network "$net" -p "127.0.0.1:$port:8080" "$image" >/dev/null
fi

for _ in $(seq 1 30); do curl -s -o /dev/null "http://127.0.0.1:$port/" && break; sleep 1; done

check "the page" 200 / "Content-Security-Policy: default-src 'self'"
check "nosniff" 200 / "X-Content-Type-Options: nosniff"
check "a page path falls back to the app" 200 /runs
check "a missing file is a 404" 404 /missing.json
check "a missing asset is a 404" 404 /assets/missing.js
if [[ "$mode" == compose ]]; then
  check "the API is proxied" 200 /v1/runs
  body=$(curl -s "http://127.0.0.1:$port/v1/runs")
  if [[ "$body" == *'"stub": true'* && "$body" == *'"host": "127.0.0.1:'* ]]; then
    echo "ok   the proxy keeps the browser's Host"
  else
    echo "FAIL the proxy: $body"; failures=$((failures + 1))
  fi
  check "no seed in compose mode" 404 /seed.json
else
  check "the seed is served" 200 /seed.json
  if curl -s -D - -o /dev/null -H 'Accept-Encoding: gzip' "http://127.0.0.1:$port/seed.json" \
    | grep -qi '^Content-Encoding: gzip'; then
    echo "ok   the seed is sent compressed"
  else
    echo "FAIL /seed.json was not compressed"; failures=$((failures + 1))
  fi
  # nothing is proxied: an API path is just a page path here, answered with the app's page
  if curl -s "http://127.0.0.1:$port/v1/runs" | grep -q 'id="root"'; then
    echo "ok   nothing is proxied"
  else
    echo "FAIL /v1/runs did not answer with the app's page"; failures=$((failures + 1))
  fi
fi
if [[ $(docker exec "$net-ui" id -u) == 0 ]]; then
  echo "FAIL the server runs as root"; failures=$((failures + 1))
else
  echo "ok   not root"
fi

if ((failures)); then
  docker logs "$net-ui" 2>&1 | tail -20
  exit 1
fi
echo "all checks passed ($mode)"
