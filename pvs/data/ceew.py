"""CEEW smart meters, Mathura and Bareilly, Uttar Pradesh, India 2019-21 (Harvard Dataverse doi:10.7910/DVN/GOCHJH,
CC0; Council on Energy, Environment and Water, "What Smart Meters Can Tell Us", Agrawal, Mani, Jain and Ganesan).

Inputs (data/raw/ceew/): "CEEW - Smart meter data <district> <year>.csv" for Mathura and Bareilly, 2019-2021, one row
per meter and 3 minutes (x_Timestamp, t_kWh, z_Avg Voltage (Volt), z_Avg Current (Amp), y_Freq (Hz), meter), and one
"... Aggregated.csv" per district (daily t_kWh). 84 meters: MH01-MH47 (38, Mathura, May 2019 - Feb 2021) and BR02-BR52
(46, Bareilly, May/Jul 2019 - Oct 2021). Urban households; the dataset has no survey and no per-meter metadata
(sanctioned load, tariff, meter type are not given), so households carry only the place.

Outputs (data/processed/ceew/):
- households.jsonl: one record per meter; members, dwelling and devices unknown (left empty, never guessed);
- hourly.parquet: home, date, hour, kwh; kWh of each local clock hour = sum of its twenty 3-minute energies, kept only
  when all twenty rows exist (see the supply rule below);
- outage.parquet: home, date, hour, off_min = minutes without supply, for every kept hour that had any;
- summary.json: counts, including how many hours and days the supply rule affects.

Checks made on the source :
- Unit: t_kWh is the active energy of the 3-minute interval in kWh (not a cumulative register: 30% of consecutive values
  fall; not kW). Independent check against the meter's own voltage and current: kWh / (V x I x 3 min) has median 0.88
  for 0.1-0.4 kW intervals and 0.98-0.99 above 1 kW (power factor of small loads below 1; apparent >= active power).
  Daily totals are plausible for urban Uttar Pradesh: the median meter uses 5.8 kWh/day (quartiles 3.2-9.5); the
  largest 3-minute energy is 0.30 kWh (6 kW). The district Aggregated files equal the sum of each date's rows to 1e-12.
- Time: Indian Standard Time (no daylight saving), stamp = start of the interval: each date runs 00:00-23:57 and the
  Aggregated daily totals sum exactly those rows. Before the curfew the mean load peaks at 23:00 in summer and monsoon
  (night cooling), at 08:00-09:00 in winter (water heating) and 20:00-21:00 post-monsoon; the evening rise is steepest at
  19:45 in June and 17:45 in December, 15-25 minutes after sunset (about 19:20 and 17:30 IST). Read as UTC, these would
  fall at 01:15 and 23:15 IST.
- No duplicate (meter, stamp) rows; every stamp is on the 3-minute grid; each meter appears in one district only.
  99.7% of meter-days have all 480 rows: missing data are whole days absent (and a few partial days, mostly at the start
  or end of a record), not zero-filled.

Supply rule. 8.2% of rows have voltage 0; current, frequency and energy are then 0 too (energy > 0 on 0.4% of them,
mostly the first interval of a break: energy used before the supply failed). These rows are supply interruptions, not
missing readings: breaks last 3 minutes to 14.6 hours (median 9 minutes, never a whole day), are more frequent by day
(10-17% of the time 06:00-18:00) than at night (3-5%), coincide across meters of a district 2.5 times more often than
chance, and the intervals just before and after an isolated zero interval carry half the usual energy (supply cut
part-way through), not double, which a reading missing from a differenced register would leave. So:
- an interval with voltage 0 is an interval without supply: the household drew nothing from the grid, so it counts with
  its recorded energy (0, or the few Wh used before the cut) and the hour stays complete; outage days stay in the target;
- a row that is absent (no reading and no supply flag) makes its hour incomplete, and the hour is dropped.
Households may own inverters (battery backup): their recharging after a break is grid import and is kept as measured.

meta.exclude names meters that are not a lived-in household in the period the evaluation uses (complete days before
2020-03-22, the first COVID-19 curfew); the evaluation leaves them out:
- "mostly empty": supplied evening load (19:00-23:00) under 0.02 kW on more than three quarters of the days, i.e. no
  lights in the evening (BR42: 95% of its days read 0 kWh; BR44 from October 2019);
- "not lived in at night": in May-September the mean supplied load 00:00-05:00 is under a quarter of the 09:00-18:00
  mean, a premises used by day only such as a shop (BR19: load 06:00-19:00 on every day of the week, 0.04 kW at night
  in the monsoon when every home runs fans, unlit evenings; it carries a residential night load only from 2021).
No meter is a large or three-phase load. BR17 and BR20 report energy several times V x I x t in 2019 (their current
channel reads low; the energy is plausible); they are kept.
Dates from 2020-03-22 are kept here; the evaluation protocol decides whether to use them.

    python -m pvs.data.ceew
"""
import json
from datetime import date

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.csv as pacsv

from pvs import paths
from pvs.data import weather as WX
from pvs.data.schema import Household, write_households

RAW = paths.RAW / "ceew"
OUT = paths.PROCESSED / "ceew"
DISTRICTS = {"Mathura": ("MH", "mathura"), "Bareilly": ("BR", "bareilly")}   # district -> (meter prefix, weather location)
YEARS = (2019, 2020, 2021)
INTERVAL_MIN, PER_HOUR = 3, 20
COVID_CURFEW = date(2020, 3, 22)
UNLIT_KW, UNLIT_SHARE = 0.02, 0.75            # "mostly empty": evening load under 0.02 kW on > 3/4 of days
NIGHT_TO_DAY = 0.25                           # "not lived in at night": warm-month night load under 1/4 of day load
COLUMNS = {"x_Timestamp": "stamp", "t_kWh": "kwh", "z_Avg Voltage (Volt)": "volt", "meter": "meter"}


def readings():
    """Every 3-minute row: meter, district, stamp (IST, interval start), kwh, off (voltage 0 = no supply)."""
    parts = []
    for district, (prefix, _) in DISTRICTS.items():
        for year in YEARS:
            path = RAW / f"CEEW - Smart meter data {district} {year}.csv"
            if not (path.parent / (path.name + ".ok")).exists():
                raise FileNotFoundError(f"{path.name} is not completely downloaded (no .ok marker)")
            table = pacsv.read_csv(path, convert_options=pacsv.ConvertOptions(
                include_columns=list(COLUMNS), column_types={"x_Timestamp": pa.timestamp("s"), "meter": pa.string()}))
            df = table.to_pandas().rename(columns=COLUMNS)
            if not df["meter"].str.startswith(prefix).all():
                raise ValueError(f"{path.name}: a meter id without the {prefix} prefix")
            if (df["stamp"].dt.year != year).any():
                raise ValueError(f"{path.name}: rows outside {year}")
            df["district"] = district
            parts.append(df)
            print(json.dumps({"file": path.name, "rows": len(df), "meters": int(df["meter"].nunique())}), flush=True)
    df = pd.concat(parts, ignore_index=True)
    if (df.groupby("meter")["district"].nunique() > 1).any():
        raise ValueError("a meter id appears in both districts")
    stamp = df["stamp"]
    if ((stamp.dt.minute % INTERVAL_MIN != 0) | (stamp.dt.second != 0)).any():
        raise ValueError("a stamp off the 3-minute grid")
    if df.duplicated(["meter", "stamp"]).any():
        if df.duplicated(["meter", "stamp"]).sum() != df.duplicated().sum():
            raise ValueError("a meter has two different readings for the same 3 minutes")
        df = df.drop_duplicates()
    df["off"] = df["volt"] == 0
    df["meter"] = df["meter"].astype("category")
    return df.drop(columns="volt").sort_values(["meter", "stamp"], ignore_index=True)


def hours(df):
    """Per meter and local clock hour: energy, rows present, 3-minute intervals without supply."""
    df = df.assign(hour_start=df["stamp"].dt.floor("h"))
    g = df.groupby(["meter", "hour_start"], observed=True).agg(kwh=("kwh", "sum"), rows=("kwh", "size"),
                                                                off=("off", "sum")).reset_index()
    g["date"] = g["hour_start"].dt.date
    g["hour"] = g["hour_start"].dt.hour.astype(np.int8)
    return g


def checks(df):
    """Per-meter statistics on complete days before the curfew, for the exclusion rules."""
    pre = df[df["stamp"] < pd.Timestamp(COVID_CURFEW)]
    pre = pre.assign(day=pre["stamp"].dt.normalize(), h=pre["stamp"].dt.hour, month=pre["stamp"].dt.month)
    pre = pre[pre.groupby(["meter", "day"], observed=True)["kwh"].transform("size") == 24 * PER_HOUR]
    on = pre[~pre["off"]]
    kw = lambda x: x.mean() * 60 / INTERVAL_MIN  # noqa: E731
    day_kwh = pre.groupby(["meter", "day"], observed=True)["kwh"].sum()
    evening = on[(on["h"] >= 19) & (on["h"] < 23)].groupby(["meter", "day"], observed=True)["kwh"].agg(kw)
    warm = on[on["month"].between(5, 9)]
    night = warm[warm["h"] < 5].groupby("meter", observed=True)["kwh"].agg(kw)
    daytime = warm[(warm["h"] >= 9) & (warm["h"] < 18)].groupby("meter", observed=True)["kwh"].agg(kw)
    out = {}
    for meter in df["meter"].cat.categories:
        if meter not in day_kwh.index.get_level_values(0):
            out[meter] = {"complete_days_pre_curfew": 0}
            continue
        d, e = day_kwh.loc[meter], evening.loc[meter] if meter in evening.index.get_level_values(0) else pd.Series(dtype=float)
        ratio = night.get(meter) / daytime[meter] if meter in daytime.index and daytime[meter] > 0 and meter in night.index else None
        out[meter] = {"complete_days_pre_curfew": int(len(d)), "kwh_day_median": round(float(d.median()), 3),
                      "zero_day_share": round(float((d == 0).mean()), 3),
                      "unlit_evening_share": round(float((e < UNLIT_KW).mean()), 3) if len(e) else None,
                      "warm_night_to_day": None if ratio is None else round(float(ratio), 3)}
    return out


def households(df):
    stats = checks(df)
    span = df.groupby("meter", observed=True)["stamp"].agg(["min", "max"])
    off_share = df.groupby("meter", observed=True)["off"].mean()
    district_of = df.groupby("meter", observed=True)["district"].first()
    out = []
    for meter in sorted(district_of.index):
        district = district_of[meter]
        location = DISTRICTS[district][1]
        lat, lon = WX.LOCATIONS[location][:2]
        s = stats[meter]
        exclude = []
        if s.get("unlit_evening_share") is not None and s["unlit_evening_share"] > UNLIT_SHARE:
            exclude.append("mostly empty: no evening lighting load on most days before the curfew")
        if s.get("warm_night_to_day") is not None and s["warm_night_to_day"] < NIGHT_TO_DAY:
            exclude.append("not lived in at night: daytime-only load before the curfew (e.g. a shop)")
        out.append(Household(
            id=f"ceew:{meter}", dataset="ceew", source_id=meter, country="India", region=district,
            timezone="Asia/Kolkata", latitude=lat, longitude=lon, device_region="IN", n_people=None, members=[],
            devices={},
            facts=[f"place: {district}, Uttar Pradesh, India (urban)",
                   "the dataset records no survey: household size, members, dwelling and appliances are unknown"],
            meta={"district": district, "state": "Uttar Pradesh", "area_type": "urban", "weather": location,
                  "first_reading": str(span.loc[meter, "min"]), "last_reading": str(span.loc[meter, "max"]),
                  "supply_off_share": round(float(off_share[meter]), 4), "checks": s, "exclude": exclude}))
    return out


def main():
    df = readings()
    hh = households(df)
    write_households(hh, OUT / "households.jsonl")
    g = hours(df)
    kept = g[g["rows"] == PER_HOUR]
    home = "ceew:" + kept["meter"].astype(str)
    table = pd.DataFrame({"home": home, "date": kept["date"], "hour": kept["hour"], "kwh": kept["kwh"].astype(np.float32)})
    table.to_parquet(OUT / "hourly.parquet", index=False)
    outage = kept[kept["off"] > 0]
    pd.DataFrame({"home": "ceew:" + outage["meter"].astype(str), "date": outage["date"], "hour": outage["hour"],
                  "off_min": (outage["off"] * INTERVAL_MIN).astype(np.int16)}).to_parquet(OUT / "outage.parquet", index=False)
    # how much the supply rule matters: complete days, and those with any interval without supply
    excluded = {h.id for h in hh if h.meta["exclude"]}
    days = kept.assign(home=home).groupby(["home", "date"]).agg(n=("hour", "size"), off=("off", "sum"))
    days = days[days["n"] == 24].reset_index()
    days["pre"] = [d < COVID_CURFEW for d in days["date"]]
    evaluated = days[days["pre"] & ~days["home"].isin(excluded)]
    summary = {
        "meters": len(hh), "by_district": {d: sum(h.region == d for h in hh) for d in DISTRICTS},
        "excluded": {h.id: h.meta["exclude"] for h in hh if h.meta["exclude"]},
        "homes_with_readings": int(table["home"].nunique()), "rows": len(df), "rows_without_supply": int(df["off"].sum()),
        "rows_without_supply_with_energy": int((df["off"] & (df["kwh"] > 0)).sum()),
        "hours": len(table), "hours_dropped_incomplete": int((g["rows"] < PER_HOUR).sum()),
        "first_date": str(table["date"].min()), "last_date": str(table["date"].max()),
        "kept_hours_with_outage": int((kept["off"] > 0).sum()),
        "kept_hours_entirely_without_supply": int((kept["off"] == PER_HOUR).sum()),
        "complete_days": len(days), "complete_days_with_outage": int((days["off"] > 0).sum()),
        "evaluated_period": {"note": "complete days before 2020-03-22 of homes not excluded",
                             "complete_days": len(evaluated), "days_with_outage": int((evaluated["off"] > 0).sum()),
                             "outage_minutes_per_day_mean": round(float(evaluated["off"].mean() * INTERVAL_MIN), 1),
                             "share_of_time_without_supply": round(float(evaluated["off"].sum() / (len(evaluated) * 24 * PER_HOUR)), 4)}}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
