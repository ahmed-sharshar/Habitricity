"""DELM: South African Domestic Electrical Load Metering, hourly data 1994-2014 (DataFirst, UCT; licensed access;
Toussaint, "Domestic Electrical Load Metering, Hourly Data 1994-2014", version 1, 2019, doi:10.25828/56nh-fw77). The
NRS Load Research programme of Eskom and the municipalities (with Stellenbosch University and UCT) metered electrified
homes, mostly rural and low-income, at sites across South Africa.

Inputs (data/raw/delm_za/, as delivered by DataFirst):
- hourly_amps/<year>_A.csv, 1994-1998 and 2001-2014 (DataFirst has no 1999-2000 hourly file): RecorderID, ProfileID,
  Datefield, Unitsread (mean current in amperes over the hour), Valid (1 only if every 5-minute reading of the hour was
  valid);
- program/delm-program-files/delprocess/ (the delprocess package, v1.0) and its data/geometa: site coordinates per study
  group and year ("DLR Site coordinates.csv") and province, municipality and district per site (site_geo.csv);
- dels-2020-report.pdf (project report). The Domestic Electrical Load Survey (DataFirst studies 755 and 758, which link a profile
  to its household survey and site) is not used: no home has survey facts.

Outputs (data/processed/delm_za/): households.jsonl, hourly.parquet (home, date, hour, kwh), summary.json; per-year
intermediate files in data/raw/delm_za/extracted/.

Units and time:
- a profile is one household's current channel ("unit of analysis: households"; delprocess.getProfilePower pairs each
  current profile with its own voltage channel from 2010, and up to 12 current profiles with one recorder's voltage
  channel before). Only current is in the hourly release, so energy = mean current x 230 V x 1 h (ASSUMPTION: South
  Africa's nominal 230 V and a power factor of 1. Real voltage at the sites varies within the 207-253 V limits of NRS 048
  and fridge motors and lamps draw below unity power factor, so this is apparent energy, a few per cent above real
  energy in homes whose load is mostly resistive (kettles, plates, geysers, heaters));
- clock: stamps are local South African Standard Time (UTC+2, no daylight saving) and each stamp is the START of its
  hour ("aggregated over a 60 minute interval defined to start daily at 00:00:00 - 00:59:59", DataFirst study
  description). The mean of all 2012 homes rises at 04:00-06:00 and peaks at 18:00-19:00, as expected for SAST starts.

Decisions (ASSUMPTIONS are marked):
- Period: 2004-2014. The site of a profile is not in the hourly data (it comes with the survey); it is read from the
  recorder name. From 2004 every recorder prefix matches exactly one site of DataFirst's site list for that year
  (SITES, checked year by year against "DLR Site coordinates.csv"; ER = Westridge, the only 2004-2006 site left once
  the others are matched, and listed with ER in every year 2001-2006). Before 2004 several prefixes (G3A, GST5B, MF01B,
  LOGGER, Q, R, TB, WK, ...) fit no single site, so 1994-2003 are kept in raw/ but not used. PEL is Bophelong (the
  only 2013-14 site left; Fourways Gardens, listed in 2012-14, has no recorder in the data).
- Home = profile (a household in one study cycle). The same household is metered again in later cycles under new
  profile ids, on the same recorder, and one recorder meters several homes, so the development/test split ranks
  recorders, not profiles (pvs/evaluation/split.py UNIT): every profile of a recorder is on the same side. A household
  moved to another recorder in a later cycle could still appear on both sides (not checkable without the survey).
- An hour is kept only if Valid is 1; negative readings and hours above MAX_AMPS (an 80 A prepaid or credit-meter
  supply carries at most 60-80 A; ASSUMPTION) are dropped.
- Zero-current hours are kept: a prepaid home whose credit ran out, or a home without supply, uses no electricity,
  and no method models either. Days with no import at all are dropped by pvs/evaluation/tasks.py.
- meta.exclude: "dead channel" (no valid hour with current), "no complete day", "mostly empty" (median complete day
  under EMPTY_KWH_DAY; ASSUMPTION, lower than ECD-UY's 0.5 because Free Basic Electricity homes use 1-2 kWh a day).
  Statistics go to meter_checks.jsonl (schema.METER_KEYS).
- device_region "ZA": the library's South African stock ; CREST takes its UK
  database (pvs/baselines/crest.py).

    python -m pvs.data.delm_za [convert] [build]
"""
import csv
import json
import re
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
import pyarrow.csv as pacsv

from pvs import paths
from pvs.data.schema import Household, write_households

RAW = paths.RAW / "delm_za"
MID = RAW / "extracted"
GEO = RAW / "program" / "delm-program-files" / "delprocess" / "delprocess" / "data" / "geometa"
OUT = paths.PROCESSED / "delm_za"
YEARS = range(2004, 2015)
VOLTS = 230.0
MAX_AMPS = 80.0
EMPTY_KWH_DAY = 0.3
# recorder prefix -> site (name as in site_geo.csv, then the name shown to the planner where the source misspells it)
SITES = {"DN": "Dinokana", "DRK": "Driekoppies", "ER": "Westridge", "GT": "Greenturf", "KA": "Kabega",
         "KT": "Khayalitsha", "MT": "Matshana", "MTS": "Matshana", "VLK": "Vlaklaagte", "L": "La Lucia",
         "PT": "Peacetown", "WD": "Woodhill", "GNK": "Ga-Nkoane", "GNKT": "Ga-Nkoane", "WVL": "Wattville",
         "HKY": "Hankey", "LUK": "Ga-Luka", "LUKT": "Ga-Luka", "BTW": "Butterworth", "MSU": "Matsulu",
         "SSA": "Seloshesa", "DPG": "Dipelaneng", "PEL": "Bophelong", "PMG": "Phomolong"}
SHOWN = {"Khayalitsha": "Khayelitsha"}
PROVINCES = {"WC": "Western Cape", "EC": "Eastern Cape", "KZN": "KwaZulu-Natal", "GP": "Gauteng", "FS": "Free State",
             "LIM": "Limpopo", "MP": "Mpumalanga", "NW": "North West", "NC": "Northern Cape"}


def prefix(recorder):
    return re.sub(r"\d+[A-Z]?$", "", recorder)


def sites():
    """{site_geo name: dict(lat, lon, province, municipality, district)}"""
    with open(GEO / "site_geo.csv") as handle:
        return {r["GPSName"]: {"lat": float(r["Lat"]), "lon": float(r["Long"]), "province": PROVINCES[r["Province"]],
                               "municipality": r["Municipality"], "district": r["District"]} for r in csv.DictReader(handle)}


def weather_name(site):
    return "za_" + SHOWN.get(site, site).lower().replace("-", "_").replace(" ", "_")


def convert_year(year):
    """One year's valid hours in kWh, and per-profile reading counts."""
    target = MID / f"hourly_{year}.parquet"
    if target.exists():
        return year, "present"
    tab = pacsv.read_csv(RAW / "hourly_amps" / f"{year}_A.csv")
    frame = tab.to_pandas()
    frame["site"] = frame["RecorderID"].map(prefix).map(SITES)
    unknown = sorted(frame.loc[frame["site"].isna(), "RecorderID"].map(prefix).unique())
    if unknown:
        raise ValueError(f"{year}: recorder prefixes without a site: {unknown}")
    frame = frame.drop_duplicates(["ProfileID", "Datefield"])
    amps = frame["Unitsread"].to_numpy(float)
    ok = (frame["Valid"].to_numpy() == 1) & np.isfinite(amps) & (amps >= 0) & (amps <= MAX_AMPS)
    stats = frame.assign(valid=ok, over=amps > MAX_AMPS).groupby("ProfileID").agg(
        recorder=("RecorderID", "first"), site=("site", "first"), n=("valid", "size"), valid=("valid", "sum"),
        over=("over", "sum"))
    stamp = pd.to_datetime(frame.loc[ok, "Datefield"])
    out = pd.DataFrame({"profile": frame.loc[ok, "ProfileID"].astype(np.int64).to_numpy(), "date": stamp.dt.date.to_numpy(),
                        "hour": stamp.dt.hour.astype(np.int8).to_numpy(),
                        "kwh": (amps[ok] * VOLTS / 1000.0).astype(np.float32)})
    MID.mkdir(parents=True, exist_ok=True)
    out.to_parquet(target, index=False)
    stats.to_parquet(MID / f"stats_{year}.parquet")
    return year, f"{len(out):,} valid hours of {len(frame):,}, {len(stats)} profiles"


def convert(workers=4):
    with ProcessPoolExecutor(workers) as pool:
        for year, msg in pool.map(convert_year, YEARS):
            print(year, msg, flush=True)


def household(profile, recorder, site, geo, checks):
    shown = SHOWN.get(site, site)
    years = sorted({int(y) for y in checks["years"]})
    span = f"{years[0]}" if len(years) == 1 else f"{years[0]}-{years[-1]}"
    facts = [f"place: {shown}, {geo['municipality']} municipality, {geo['province']}, South Africa",
             f"metered by the national domestic load research programme in {span}",
             "household members, dwelling, income and appliances are not recorded"]
    return Household(id=f"delm_za:{profile}", dataset="delm_za", source_id=str(profile), country="South Africa",
                     region=shown, timezone="Africa/Johannesburg", latitude=geo["lat"], longitude=geo["lon"],
                     device_region="ZA", facts=facts,
                     meta={"weather": weather_name(site), "site": shown, "recorder": recorder,
                           "province": geo["province"], "municipality": geo["municipality"], "years": years,
                           "checks": checks, "exclude": []})


def build():
    geo = sites()
    parts = pd.concat([pd.read_parquet(MID / f"hourly_{y}.parquet") for y in YEARS], ignore_index=True)
    parts = parts.drop_duplicates(["profile", "date", "hour"])
    stats = pd.concat([pd.read_parquet(MID / f"stats_{y}.parquet").assign(year=y) for y in YEARS])
    meta = stats.groupby(level=0).agg(recorder=("recorder", "first"), site=("site", "first"), n=("n", "sum"),
                                      valid=("valid", "sum"), over=("over", "sum"))
    years = stats[stats["valid"] > 0].groupby(level=0)["year"].apply(list)
    complete = parts.groupby(["profile", "date"])["hour"].transform("size") == 24
    days = parts[complete].groupby(["profile", "date"])["kwh"].sum()
    median = days.groupby(level=0).median()
    n_days = days.groupby(level=0).size()
    lit = parts[parts["kwh"] > 0].groupby("profile").size()
    out, reasons = [], {}
    for profile, row in meta.iterrows():
        checks = {"readings": int(row["n"]), "valid_share": round(float(row["valid"] / row["n"]), 4) if row["n"] else None,
                  "over_max": int(row["over"]), "hours_with_current": int(lit.get(profile, 0)),
                  "complete_days": int(n_days.get(profile, 0)),
                  "median_day_kwh": round(float(median[profile]), 3) if profile in median.index else None,
                  "years": [int(y) for y in years.get(profile, [])] or [int(stats.loc[[profile], "year"].min())]}
        h = household(int(profile), row["recorder"], row["site"], geo[row["site"]], checks)
        if not checks["hours_with_current"]:
            h.meta["exclude"].append("dead channel")
        elif not checks["complete_days"]:
            h.meta["exclude"].append("no complete day")
        elif checks["median_day_kwh"] < EMPTY_KWH_DAY:
            h.meta["exclude"].append("mostly empty")
        for r in h.meta["exclude"]:
            reasons[r] = reasons.get(r, 0) + 1
        out.append(h)
    OUT.mkdir(parents=True, exist_ok=True)
    write_households(out, OUT / "households.jsonl")
    keep = {int(h.source_id) for h in out}
    parts = parts[parts["profile"].isin(keep)]
    parts["home"] = ("delm_za:" + parts["profile"].astype(str)).astype("category")
    parts[["home", "date", "hour", "kwh"]].to_parquet(OUT / "hourly.parquet", index=False)
    usable = [h for h in out if not h.meta["exclude"]]
    summary = {"profiles": len(out), "excluded": reasons, "usable": len(usable),
               "recorders": len({h.meta["recorder"] for h in out}),
               "usable_by_site": pd.Series([h.region for h in usable]).value_counts().to_dict(),
               "hours": len(parts), "first": str(parts["date"].min()), "last": str(parts["date"].max()),
               "valid_share_of_readings": round(float(meta["valid"].sum() / meta["n"].sum()), 4),
               "median_day_kwh_usable": round(float(np.median([median[int(h.source_id)] for h in usable])), 3)}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    steps = sys.argv[1:] or ["convert", "build"]
    if "convert" in steps:
        convert()
    if "build" in steps:
        build()
