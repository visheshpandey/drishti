"""Write data/monitors.geojson from OpenAQ v3 (all Indian locations with a PM2.5 sensor).

    python scripts/fetch_monitors.py        # needs OPENAQ_API_KEY in .env (free: https://explore.openaq.org/register)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> None:
    env = ROOT.parent / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))
    from app.config import settings
    from app.connectors import pm_data
    from app.services.pm_training import write_monitors_geojson

    if not settings.openaq_api_key:
        sys.exit("ERROR: OPENAQ_API_KEY is not set in .env")
    locs = pm_data.openaq_india_pm25_locations()
    print(f"wrote {write_monitors_geojson(locs)} ({len(locs)} monitors)")


if __name__ == "__main__":
    main()
