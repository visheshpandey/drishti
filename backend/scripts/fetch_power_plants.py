"""Extract India's combustion power plants from the WRI Global Power Plant Database v1.3 (CC BY 4.0).

    python scripts/fetch_power_plants.py     # writes data/power_plants_india.csv (name, fuel, capacity_mw, lat, lon)

Source: https://datasets.wri.org/dataset/globalpowerplantdatabase . Only NO2-emitting fuels are kept; hydro, solar,
wind, nuclear and geothermal are dropped.
"""
from __future__ import annotations

import csv
import io
import urllib.request
import zipfile
from pathlib import Path

URL = "https://wri-dataportal-prod.s3.amazonaws.com/manual/global_power_plant_database_v_1_3.zip"
OUT = Path(__file__).resolve().parents[1] / "data" / "power_plants_india.csv"
FUELS = {"Coal", "Gas", "Oil", "Biomass", "Petcoke", "Cogeneration", "Waste", "Other"}


def main() -> None:
    raw = urllib.request.urlopen(URL, timeout=120).read()
    z = zipfile.ZipFile(io.BytesIO(raw))
    rows = csv.DictReader(io.TextIOWrapper(z.open("global_power_plant_database.csv"), encoding="utf-8"))
    keep = [r for r in rows if r["country"] == "IND" and r["primary_fuel"] in FUELS]
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["name", "fuel", "capacity_mw", "lat", "lon"])
        for r in sorted(keep, key=lambda r: -float(r["capacity_mw"] or 0)):
            w.writerow([r["name"], r["primary_fuel"], r["capacity_mw"], r["latitude"], r["longitude"]])
    print(f"{len(keep)} plants -> {OUT}")


if __name__ == "__main__":
    main()
