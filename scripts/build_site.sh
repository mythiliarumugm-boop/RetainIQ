#!/usr/bin/env bash
# Assemble the project site into site/_site (what GitHub Pages serves).
#   scripts/build_site.sh            then open site/_site/index.html via a local server:
#   python -m http.server -d site/_site 8080
set -euo pipefail
cd "$(dirname "$0")/.."

(cd site && npm ci --silent && npx tsc)

out=site/_site
mkdir -p "$out/assets" "$out/data" "$out/dist/src"
cp site/index.html site/styles.css "$out/"
cp site/data/summary.json "$out/data/"
cp site/dist/src/*.js "$out/dist/src/"
cp reports/figures/driver_strength.png reports/figures/fairness_recall.png "$out/assets/"
cp docs/images/*.png "$out/assets/"
echo "site built in $out"
