"""Entry point for the Vercel deployment: exposes the FastAPI app as `app`.

The real code lives in src/ (package `api`, which is also why this folder is named api: Vercel
looks for functions there). Set DEMO_MODE=1 on Vercel to get the read-only public demo.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
# This folder itself can be registered as a package called "api"; drop that so src/api is imported.
sys.modules.pop("api", None)
os.environ.setdefault("ALGO_DB", str(ROOT / "api" / "market.db"))

from api.main import app

__all__ = ["app"]
