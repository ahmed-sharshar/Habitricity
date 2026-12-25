"""Build pvs/devices/library.csv from the CREST Demand Model v2.3.3 workbook and pvs/devices/extra_devices.csv.

Every CREST value is read from its workbook cell (sheet AppliancesAndWaterFixtures): operating power (column BD UK,
BG India 2016), standby power (BL / BO), annual energy (AV / AY) and mean cycle length (R). Only device properties are
taken; CREST's ownership shares, activity probabilities and calibration scalars (population statistics) are not.

    python -m pvs.devices.build_library [path/to/CREST_Demand_Model_v2.3.3.xlsm]
"""
import csv
import hashlib
import sys
import warnings
from pathlib import Path

import openpyxl
from openpyxl.utils import column_index_from_string

from pvs.paths import RAW

HERE = Path(__file__).resolve().parent
DEFAULT_WORKBOOK = RAW / "crest" / "CREST_Demand_Model_v2.3.3.xlsm"
OUT = HERE / "library.csv"
FIELDS = ["key", "label", "category", "mode", "power_w", "standby_w", "cycle_min", "annual_kwh", "min_minutes",
          "max_minutes", "region", "source", "note"]

# CREST short name -> (key, category, mode, min_minutes, max_minutes). Durations bound one use of the device.
CREST_MAP = {
    "CHEST_FREEZER": ("freezer_chest", "cold", "cold", None, None),
    "FRIDGE_FREEZER": ("fridge_freezer", "cold", "cold", None, None),
    "FRIDGE": ("fridge", "cold", "cold", None, None),
    "UPRIGHT_FREEZER": ("freezer_upright", "cold", "cold", None, None),
    "ANSWER_MACHINE": ("answer_machine", "electronics", "standby_only", None, None),
    "CD_PLAYER": ("cd_player", "electronics", "duration", 10, 600),
    "CLOCK": ("clock", "electronics", "standby_only", None, None),
    "PHONE": ("cordless_phone", "electronics", "standby_only", None, None),
    "HIFI": ("hifi", "electronics", "duration", 10, 600),
    "IRON": ("iron", "other", "duration", 5, 120),
    "VACUUM": ("vacuum", "other", "duration", 5, 60),
    "FAX": ("fax", "electronics", "standby_only", None, None),
    "PC": ("desktop_pc", "electronics", "duration", 10, 720),
    "PRINTER": ("printer", "electronics", "duration", 1, 10),
    "TV1": ("tv", "electronics", "duration", 10, 600),
    "VCR_DVD": ("dvd_player", "electronics", "duration", 10, 300),
    "RECEIVER": ("set_top_box", "electronics", "duration", 10, 600),
    "HOB": ("electric_hob", "cooking", "duration", 5, 120),
    "OVEN": ("electric_oven", "cooking", "duration", 10, 180),
    "MICROWAVE": ("microwave", "cooking", "duration", 1, 30),
    "KETTLE": ("kettle", "cooking", "cycle", None, None),
    "SMALL_COOKING": ("toaster", "cooking", "cycle", None, None),
    "DISH_WASHER": ("dishwasher", "wet", "cycle", None, None),
    "TUMBLE_DRYER": ("tumble_dryer", "wet", "cycle", None, None),
    "WASHING_MACHINE": ("washing_machine", "wet", "cycle", None, None),
    "WASHER_DRYER": ("washer_dryer", "wet", "cycle", None, None),
    "DESWH": ("immersion_heater", "water", "water", None, None),
    "E_INST": ("instant_water_heater", "water", "water", None, None),
    "ELEC_SHOWER": ("electric_shower", "water", "water", None, None),
}
# (region, power column, standby column, annual-energy column)
REGIONS = (("UK", "BD", "BL", "AV"), ("IN", "BG", "BO", "AY"))
INDIA_NOTE = "CREST India database, year 2016 column"


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _num(value):
    return None if value is None or value == "" else round(float(value), 4)


def crest_rows(workbook):
    warnings.filterwarnings("ignore")
    sheet = openpyxl.load_workbook(workbook, read_only=True, data_only=True)["AppliancesAndWaterFixtures"]
    col = lambda row, letter: row[column_index_from_string(letter) - 1]  # noqa: E731
    out = []
    for row in sheet.iter_rows(min_row=9, max_row=106, values_only=True):
        short = col(row, "E")
        if short not in CREST_MAP:
            continue
        key, category, mode, lo, hi = CREST_MAP[short]
        india_equivalent = col(row, "D")
        for region, power, standby, annual in REGIONS:
            if region == "IN" and india_equivalent is None:
                continue            # CREST copies UK values when India has no equivalent device; keep only UK then
            out.append({
                "key": key, "label": col(row, "C"), "category": category, "mode": mode,
                "power_w": _num(col(row, power)), "standby_w": _num(col(row, standby)),
                "cycle_min": _num(col(row, "R")) if mode == "cycle" else None,
                "annual_kwh": _num(col(row, annual)) if mode == "cold" else None,
                "min_minutes": lo, "max_minutes": hi, "region": region,
                "source": "CREST2.3.3",
                "note": f"{short}; {INDIA_NOTE}" if region == "IN" else f"{short}; UK 'Any year' column",
            })
    return out


def build(workbook=DEFAULT_WORKBOOK):
    rows = crest_rows(workbook)
    with open(HERE / "extra_devices.csv", newline="") as handle:
        extra = list(csv.DictReader(handle))
    keys = {(r["key"], r["region"]) for r in rows}
    for r in extra:
        if (r["key"], r["region"]) in keys:
            raise ValueError(f"duplicate device {r['key']} / {r['region']}")
        rows.append({k: (r[k] if r[k] != "" else None) for k in FIELDS})
    rows.sort(key=lambda r: (r["category"], r["key"], r["region"]))
    with open(OUT, "w", newline="") as handle:
        handle.write(f"# generated by pvs/devices/build_library.py from CREST_Demand_Model_v2.3.3.xlsm "
                     f"(sha256 {_sha256(workbook)}) and extra_devices.csv; do not edit by hand\n")
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return rows


if __name__ == "__main__":
    built = build(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_WORKBOOK)
    print(f"{len(built)} device rows written to {OUT}")
