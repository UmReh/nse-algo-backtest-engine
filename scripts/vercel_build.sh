#!/usr/bin/env bash
# Runs on Vercel at build time (see vercel.json): fetch the demo data, then build the web panel.
# The price data is downloaded here and written to api/market.db, which is git-ignored.
set -euo pipefail

python3 -m venv .build-venv
.build-venv/bin/pip install --quiet -r requirements-build.txt
PYTHONPATH=src .build-venv/bin/python scripts/build_demo_data.py --out api/market.db
npm --prefix frontend run build
