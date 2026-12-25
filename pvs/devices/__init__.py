"""Device library: physical properties of household devices, each with a source.

A dataset declares its device region ("UK", "IN", "MG", "JP" or "UY"). A device is read from that region's row, else
the GLOBAL row, else the UK row (as the CREST workbook itself does for Indian devices without an Indian entry),
else the Indian row (fans, coolers, air conditioners and geysers have only Indian entries).
"MG" is the low-power stock of homes on African solar mini-grids (small AC LED bulbs, small TVs, radios, efficient
fans and fridges; extra_devices.csv); a device without an MG row is read from GLOBAL, then IN, then UK.
"JP" (Tokyo 2017-18, 100 V stock) and "UY" (Uruguay 2019-20)
are rows from national label registries, catalogues and metered studies (extra_devices.csv), never from the evaluation meters.
"""
import csv
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

LIBRARY = Path(__file__).resolve().parent / "library.csv"
FALLBACK = ("GLOBAL", "UK", "IN")
FALLBACK_OF = {"MG": ("GLOBAL", "IN", "UK")}
MODES = ("cold", "cycle", "duration", "standby_only", "water", "thermal", "auxiliary", "lighting")
AC_KEYS = ("air_conditioner", "air_conditioner_large")     # room air conditioners (JP: small bedroom and large living-room units)
TANK_KEYS = ("immersion_heater", "geyser", "ecocute")        # electric hot-water tanks (ecocute: heat-pump water heater, JP)


@dataclass(frozen=True)
class Device:
    key: str
    label: str
    category: str
    mode: str
    power_w: float
    standby_w: float
    cycle_min: float | None
    annual_kwh: float | None
    min_minutes: float | None
    max_minutes: float | None
    region: str
    source: str
    note: str


def _float(value):
    return None if value in (None, "") else float(value)


@lru_cache(maxsize=None)
def _rows():
    with open(LIBRARY, newline="") as handle:
        lines = [line for line in handle if not line.startswith("#")]
    table = {}
    for r in csv.DictReader(lines):
        if r["mode"] not in MODES:
            raise ValueError(f"unknown mode {r['mode']} for {r['key']}")
        table[(r["key"], r["region"])] = Device(
            key=r["key"], label=r["label"], category=r["category"], mode=r["mode"],
            power_w=_float(r["power_w"]) or 0.0, standby_w=_float(r["standby_w"]) or 0.0,
            cycle_min=_float(r["cycle_min"]), annual_kwh=_float(r["annual_kwh"]),
            min_minutes=_float(r["min_minutes"]), max_minutes=_float(r["max_minutes"]),
            region=r["region"], source=r["source"], note=r["note"] or "")
    return table


def keys():
    return sorted({k for k, _ in _rows()})


def get(key, region):
    rows = _rows()
    for r in (region, *FALLBACK_OF.get(region, FALLBACK)):
        if (key, r) in rows:
            return rows[(key, r)]
    raise KeyError(f"device {key!r} is not in the library")


def catalogue(region):
    """Every device as seen from one region: {key: Device} (devices with only MG rows exist only for mini-grid homes)."""
    out = {}
    for k in keys():
        try:
            out[k] = get(k, region)
        except KeyError:
            pass
    return out
