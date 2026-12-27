#!/bin/sh
# Lighthouse (speed, accessibility, best practices, search) on the signed-in page, desktop and phone.
# Runs in a Node container against a Chromium already listening with remote debugging, so nothing is installed.
#
#   chromium-browser --headless=new --remote-debugging-port=9334 --user-data-dir=/tmp/lh-chrome &
#   PHOTOINDEX_COOKIE='photoindex_session=…' scripts/lighthouse.sh http://127.0.0.1:8791/ /tmp/lh
#
# The cookie is the one the page sets after signing in (browser tools, Storage). Reports: <out>/desktop.report.html
# and <out>/mobile.report.html. "SEO" stays low on purpose: the page asks search engines not to list it.
set -eu
url=${1:?url}; out=${2:?output folder}; port=${LIGHTHOUSE_PORT:-9334}
mkdir -p "$out"
for form in desktop mobile; do
  preset=""; [ "$form" = desktop ] && preset="--preset=desktop"
  docker rm -f pi-lighthouse >/dev/null 2>&1 || true
  docker run --name pi-lighthouse --network host -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$out":/out \
    node:26.15.0-alpine3.24 npx -y lighthouse@13.9.1 "$url" --port="$port" $preset --quiet \
    --extra-headers="{\"Cookie\": \"${PHOTOINDEX_COOKIE:-}\"}" --output=json --output=html --output-path="/out/$form" >/dev/null
  docker rm -f pi-lighthouse >/dev/null
  node_scores=$(python3 -c "import json,sys; r=json.load(open(sys.argv[1])); print(', '.join(f\"{c['title']} {round((c['score'] or 0)*100)}\" for c in r['categories'].values()))" "$out/$form.report.json")
  echo "$form: $node_scores"
done
