#!/usr/bin/env bash
# Runs on Vercel at build time (see vercel.json): check the code arrived, fetch the demo data, then
# build the web panel. The price data is downloaded here into api/market.db, which is git-ignored.
set -euo pipefail

# OUTSIDE the project folder: anything left inside it is packed into the function bundle (this venv,
# at about 240 MB, broke the size limit when it lived in .build-venv/).
VENV="${TMPDIR:-/tmp}/build-venv"
python3 -m venv "$VENV"
"$VENV/bin/pip" install --quiet -r requirements.txt -r requirements-build.txt

# First check, before any download: the code the function needs is really here.
if ! PYTHONPATH=src "$VENV/bin/python" -c "import engine.data.ingest, engine.data.feed, api.main"; then
  echo "ERROR: code missing from deployment bundle (check .vercelignore). The import error is above." >&2
  exit 1
fi

PYTHONPATH=src "$VENV/bin/python" scripts/build_demo_data.py --out api/market.db
npm --prefix frontend run build
