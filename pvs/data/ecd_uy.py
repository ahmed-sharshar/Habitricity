"""ECD-UY, total household consumption (THC) of Uruguay 2019-20 (figshare collection 5428608, licence CC0 on figshare;
Chavat, Nesmachnow, Graneri and Alvez, "ECD-UY, detailed household electricity consumption dataset of Uruguay",
Scientific Data 9:21, 2022, doi:10.1038/s41597-022-01122-x; smart meters of UTE, the national utility).

Inputs (data/raw/ecd_uy/):
- thc/customers.csv: customer_id, tension (BT 230 V / BT 400 V), tariff, power (contracted, W), department, section,
  segment, zone (census geography);
- thc/consumption_data_YYYYMM.csv.tar.gz (Jan 2019 - 3 Nov 2020): rows "datetime (epoch, UTC), id, value (kWh)", one per
  15 minutes;
The dataset's other subsets (single water heaters and appliances) are not used.

Outputs (data/processed/ecd_uy/): households.jsonl, hourly.parquet (home, date, hour, kwh: complete local clock hours),
summary.json; per-month intermediate files in data/raw/ecd_uy/extracted/.

Units and time (checked on July 2019):
- value: kWh per 15 minutes (paper, Table 4); 0.001 kWh steps. Homes on the single-rate residential tariff TRS have a
  median of 7.7 kWh/day (234 kWh a month), UTE's published residential average being 228 kWh a month (paper).
- clock: Uruguay keeps UTC-3 all year (no daylight saving since 2015), so local = UTC - 3 h.
- a stamp is the END of its quarter hour: homes on the two- and three-band tariffs (TRD, TRT; peak 17-23 h) drop sharply
  at stamp 17:15 and rise sharply at stamp 23:15, one record after each price change, and the TRT valley's timers show at
  00:15; single-rate homes show no step. So clock quarter = stamp - 15 min (as for GoiEner).

Decisions (ASSUMPTIONS are marked):
- Households: customers.csv is not only homes. It also holds general-service (TGS), public-lighting and utility tariffs
  and "UTE-FRON" border points of up to 45 MWh a day. Kept: the residential tariffs of the paper, TRS (residential
  simple), TRD (double band), TRT (triple band), TCB (basic consumption), TCBT (discount TCB for low-income households),
  and TCBD (not described in the paper; a TCB variant with medians like TCB's; ASSUMPTION): 101,316 customers.
- Sample (ASSUMPTION, a size decision only): the first SAMPLE residential customers by the split's own id hash
  (pvs/evaluation/split.py: sha256 "pvs-split-2026-11-27:ecd_uy:<id>") are converted; the rest are never read. The rank
  uses ids only, so development homes (the first N_DEV) and test homes come from one id-ordered list.
- A run of FILL_RUN or more consecutive identical readings (zero or not) is dropped: the utility replaced missing data by
  zeros or by mean values before release (paper, Technical Validation, Fig. 9), and a lived-in home with a cycling fridge
  does not repeat a 1 Wh-resolution reading for two hours. In September 2019 (sampled homes, 26.1 M readings) the rule
  dropped 10.8%: 88% of them exact zeros (runs of median 5 h, 1% over 21 days: meter off, empty homes, zero fills), the
  rest repeated small values (median 24 W, half under 20 W: an empty home's standby, read exactly, plus some mean
  fills). Run lengths fall smoothly from 3 to 8 quarters (286k, 110k, 52k, 27k, 16k, 10k runs), so the threshold sits on
  a smooth tail. Empty-home hours go too; no method models vacancy.
- Negative readings are dropped, and so is any quarter hour above 1.5 x the contracted power for 15 minutes (a meter or
  billing artefact; ASSUMPTION on the margin).
- An hour is kept only with all four quarter hours. Evaluation days end before Uruguay's COVID-19 health emergency
  (13 March 2020; pvs/evaluation/tasks.py).
- device_region "UY": the library's Uruguayan stock (CREST takes its UK database).
- Coordinates: the department capital (weather location per department).
- meta.exclude: "mostly empty" (median complete day under 0.5 kWh before the emergency; ASSUMPTION, as for GoiEner),
  "no complete day", "mostly filled" (over 30% of readings dropped as fills; ASSUMPTION). Statistics go to
  meter_checks.jsonl (schema.METER_KEYS).

    python -m pvs.data.ecd_uy [convert] [build]
"""
import hashlib
import json
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import date

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.csv as pacsv

from pvs import paths
from pvs.data.schema import Household, write_households

RAW = paths.RAW / "ecd_uy"
MID = RAW / "extracted"
OUT = paths.PROCESSED / "ecd_uy"
SALT = "pvs-split-2026-11-27"                     # the split's salt: the sample is a prefix of the split's ranking
SAMPLE = 10000
RESIDENTIAL = {"TRS": "residential tariff, one price all day (TRS)",
               "TRD": "residential tariff with two time bands (TRD)",
               "TRT": "residential tariff with three time bands (TRT)",
               "TCB": "basic-consumption residential tariff (TCB)",
               "TCBT": "discounted basic-consumption tariff for low-income households (TCBT)",
               "TCBD": "basic-consumption residential tariff, variant TCBD (not described in the dataset paper)"}
FILL_RUN = 8                                       # quarter hours: 2 h of identical readings
OVER_POWER = 1.5
EMPTY_KWH_DAY, FILLED_SHARE = 0.5, 0.3
EMERGENCY = date(2020, 3, 13)
UTC_OFFSET_S, END_SHIFT_S = -3 * 3600, -900
# INE department codes (Montevideo 1, then alphabetical): name, capital, latitude, longitude
DEPARTMENTS = {1: ("Montevideo", "Montevideo", -34.90, -56.19), 2: ("Artigas", "Artigas", -30.40, -56.47),
               3: ("Canelones", "Canelones", -34.52, -56.28), 4: ("Cerro Largo", "Melo", -32.37, -54.17),
               5: ("Colonia", "Colonia del Sacramento", -34.47, -57.84), 6: ("Durazno", "Durazno", -33.38, -56.52),
               7: ("Flores", "Trinidad", -33.52, -56.90), 8: ("Florida", "Florida", -34.10, -56.21),
               9: ("Lavalleja", "Minas", -34.38, -55.24), 10: ("Maldonado", "Maldonado", -34.91, -54.96),
               11: ("Paysandu", "Paysandu", -32.32, -58.08), 12: ("Rio Negro", "Fray Bentos", -33.13, -58.30),
               13: ("Rivera", "Rivera", -30.90, -55.55), 14: ("Rocha", "Rocha", -34.48, -54.33),
               15: ("Salto", "Salto", -31.38, -57.96), 16: ("San Jose", "San Jose de Mayo", -34.34, -56.71),
               17: ("Soriano", "Mercedes", -33.25, -58.03), 18: ("Tacuarembo", "Tacuarembo", -31.71, -55.98),
               19: ("Treinta y Tres", "Treinta y Tres", -33.23, -54.38)}
MONTHS = [f"{y}{m:02d}" for y in (2019, 2020) for m in range(1, 13) if (y, m) <= (2020, 11)]


def weather_name(dept):
    return "uy_" + DEPARTMENTS[dept][0].lower().replace(" ", "_")


def customers():
    table = pd.read_csv(RAW / "thc" / "customers.csv")
    table["tension"], table["tariff"] = table["tension"].str.strip(), table["tariff"].str.strip()
    return table


def sample(table):
    res = table[table["tariff"].isin(RESIDENTIAL)].copy()
    res["rank"] = [hashlib.sha256(f"{SALT}:ecd_uy:ecd_uy:{c}".encode()).hexdigest() for c in res["customer_id"]]
    return res.sort_values("rank").head(SAMPLE).drop(columns="rank")


def convert_month(args):
    """One month: cleaned complete hours of the sampled homes, and per-home reading counts."""
    month, ids, cap_kwh = args
    target = MID / f"hourly_{month}.parquet"
    if target.exists():
        return month, "present"
    proc = subprocess.Popen(["tar", "-xzOf", str(RAW / "thc" / f"consumption_data_{month}.csv.tar.gz")], stdout=subprocess.PIPE)
    tab = pacsv.read_csv(proc.stdout, read_options=pacsv.ReadOptions(block_size=1 << 26),
                         convert_options=pacsv.ConvertOptions(column_types={"datetime": pa.int64(), "id": pa.int32(),
                                                                            "value": pa.float64()}))
    proc.wait()
    cid, ts, v = tab["id"].to_numpy(), tab["datetime"].to_numpy(), tab["value"].to_numpy(zero_copy_only=False)
    keep = np.isin(cid, ids)
    cid, ts, v = cid[keep], ts[keep] + UTC_OFFSET_S + END_SHIFT_S, v[keep]   # local clock, quarter-hour start
    order = np.lexsort((ts, cid))
    cid, ts, v = cid[order], ts[order], v[order]
    first = np.r_[True, (cid[1:] != cid[:-1]) | (ts[1:] != ts[:-1])]             # duplicate stamps: first kept
    cid, ts, v = cid[first], ts[first], v[first]
    same = np.r_[False, (v[1:] == v[:-1]) & (cid[1:] == cid[:-1]) & (ts[1:] - ts[:-1] == 900)]
    run_id = np.cumsum(~same)
    run_len = np.bincount(run_id)[run_id]
    filled = run_len >= FILL_RUN
    cap = cap_kwh[np.searchsorted(ids, cid)]
    bad = (v < 0) | (v > cap) | ~np.isfinite(v)
    ok = ~filled & ~bad
    stats = pd.DataFrame({"id": cid, "filled": filled, "bad": bad}).groupby("id").agg(n=("filled", "size"),
                                                                                       filled=("filled", "sum"), bad=("bad", "sum"))
    hour_s = ts[ok] // 3600 * 3600
    frame = pd.DataFrame({"id": cid[ok], "hour_s": hour_s, "kwh": v[ok]})
    hourly = frame.groupby(["id", "hour_s"])["kwh"].agg(["sum", "size"]).reset_index()
    stamp = pd.to_datetime(hourly["hour_s"], unit="s")
    # partial hours are kept with their count: a month's first reading belongs to the previous month's last hour
    out = pd.DataFrame({"id": hourly["id"].astype(np.int32), "date": stamp.dt.date, "hour": stamp.dt.hour.astype(np.int8),
                        "kwh": hourly["sum"].astype(np.float64), "quarters": hourly["size"].astype(np.int8)})
    MID.mkdir(parents=True, exist_ok=True)
    out.to_parquet(target, index=False)
    stats.to_parquet(MID / f"stats_{month}.parquet")
    return month, f"{len(out):,} hours, {int(stats['filled'].sum()):,} filled and {int(stats['bad'].sum()):,} bad readings dropped"


def convert(workers=6):
    homes = sample(customers()).sort_values("customer_id")
    ids = homes["customer_id"].to_numpy(np.int32)
    cap = (homes["power"].to_numpy(float) / 1000.0 * 0.25 * OVER_POWER)
    with ProcessPoolExecutor(workers) as pool:
        for month, msg in pool.map(convert_month, [(m, ids, cap) for m in MONTHS]):
            print(month, msg, flush=True)


def household(row, checks):
    dept = int(row["department"])
    name, capital, lat, lon = DEPARTMENTS[dept]
    tension = row["tension"]
    facts = [f"place: {name} department, Uruguay (capital {capital})",                  # census codes stay in meta
             f"contracted tariff: {RESIDENTIAL[row['tariff']]}",
             f"contracted power (a limit of the connection, not consumption): {row['power'] / 1000:.1f} kW",
             f"supply: {'single-phase 230 V' if '230' in tension else 'three-phase 400 V'}",
             "household members, dwelling and appliances are not recorded"]
    return Household(id=f"ecd_uy:{row['customer_id']}", dataset="ecd_uy", source_id=str(row["customer_id"]),
                     country="Uruguay", region=name, timezone="America/Montevideo", latitude=lat, longitude=lon,
                     device_region="UY", facts=facts,
                     meta={"weather": weather_name(dept), "department": dept, "section": int(row["section"]),
                           "segment": int(row["segment"]), "zone": int(row["zone"]), "tariff": row["tariff"],
                           "power_kw": row["power"] / 1000, "tension": tension, "checks": checks, "exclude": []})


def build():
    homes = sample(customers()).set_index("customer_id")
    parts = pd.concat([pd.read_parquet(MID / f"hourly_{m}.parquet") for m in MONTHS], ignore_index=True)
    stats = pd.concat([pd.read_parquet(MID / f"stats_{m}.parquet") for m in MONTHS]).groupby(level=0).sum()
    hourly = parts.groupby(["id", "date", "hour"], as_index=False).agg(kwh=("kwh", "sum"), quarters=("quarters", "sum"))
    hourly = hourly[hourly["quarters"] == 4].drop(columns="quarters")       # an hour needs its four quarter hours
    hourly["kwh"] = hourly["kwh"].astype(np.float32)
    pre = hourly[hourly["date"] < EMERGENCY]
    complete = pre.groupby(["id", "date"])["hour"].transform("size") == 24
    days = pre[complete].groupby(["id", "date"])["kwh"].sum()
    median = days.groupby(level=0).median()
    n_days = days.groupby(level=0).size()
    out, reasons = [], {}
    for cid, row in homes.iterrows():
        s = stats.loc[cid] if cid in stats.index else None
        checks = {"readings": int(s["n"]) if s is not None else 0,
                  "filled_share": round(float(s["filled"] / s["n"]), 4) if s is not None and s["n"] else None,
                  "bad_readings": int(s["bad"]) if s is not None else 0,
                  "complete_days_pre_emergency": int(n_days.get(cid, 0)),
                  "median_day_kwh": round(float(median[cid]), 3) if cid in median.index else None}
        h = household({**row.to_dict(), "customer_id": cid}, checks)
        if not checks["complete_days_pre_emergency"]:
            h.meta["exclude"].append("no complete day")
        elif checks["median_day_kwh"] < EMPTY_KWH_DAY:
            h.meta["exclude"].append("mostly empty")
        if checks["filled_share"] is not None and checks["filled_share"] > FILLED_SHARE:
            h.meta["exclude"].append("mostly filled")
        for r in h.meta["exclude"]:
            reasons[r] = reasons.get(r, 0) + 1
        out.append(h)
    OUT.mkdir(parents=True, exist_ok=True)
    write_households(out, OUT / "households.jsonl")
    hourly["home"] = ("ecd_uy:" + hourly["id"].astype(str)).astype("category")
    hourly[["home", "date", "hour", "kwh"]].to_parquet(OUT / "hourly.parquet", index=False)
    summary = {"residential_customers": int(customers()["tariff"].isin(RESIDENTIAL).sum()), "sampled": len(out),
               "excluded": reasons, "usable": sum(not h.meta["exclude"] for h in out), "hours": len(hourly),
               "first": str(hourly["date"].min()), "last": str(hourly["date"].max()),
               "tariffs": homes["tariff"].value_counts().to_dict(),
               "filled_share_of_readings": round(float(stats["filled"].sum() / stats["n"].sum()), 4),
               "median_day_kwh_pre_emergency": round(float(median.median()), 3)}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    steps = sys.argv[1:] or ["convert", "build"]
    if "convert" in steps:
        convert()
    if "build" in steps:
        build()
