#!/usr/bin/env bash
# Behaviour of the generated rules (platform/slo/rule-tests): the declaration webapp.yaml is rendered without a cluster
# (`slo-platform render --standalone`: the slo chart, then Pyrra's own generator — the rules a cluster gets), and every
# *.test.yaml scenario runs against the rule file with `promtool test rules`: given these series, this alert fires at
# this minute, that one stays quiet. Seconds, where a fault experiment on a cluster takes hours.
# Needs helm, promtool, PyYAML and Pyrra (a pyrra binary, or docker / podman). Portable: macOS bash 3 and Linux.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
PROMTOOL=${PROMTOOL:-promtool}
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
"$PY" -I bin/slo-platform render --standalone platform/slo/rule-tests/webapp.yaml --out "$tmp/generated" > "$tmp/render.log" \
  || { cat "$tmp/render.log"; echo "✗ render --standalone"; exit 1; }
cp platform/slo/rule-tests/*.test.yaml "$tmp/"
failed=0
for t in "$tmp"/*.test.yaml; do
  n=$(grep -c '^  - name:' "$t")
  if $PROMTOOL test rules "$t" > "$tmp/promtool.log" 2>&1; then
    echo "✓ $(basename "$t"): $n scenario(s)"
  else
    failed=1
    echo "✗ $(basename "$t")"
    sed 's/^/    /' "$tmp/promtool.log"
  fi
done
exit "$failed"
