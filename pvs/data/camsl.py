"""CAMSL smart meters, Tokyo 2017-18 (Mendeley Data doi:10.17632/cmpsyncmmk.1, CC BY 4.0; Kiguchi, Weeks and Arakawa,
"Predicting winners and losers under time-of-use tariffs using smart meter data", Energy 236:121438, 2021; customers of
Looop Inc., a retailer that entered Tokyo after the 2016 retail deregulation; GitHub smapenergy/CAMSL).

Inputs (data/raw/camsl/public.zip, unpacked once into extracted/public/):
- customer_info.csv: the 1,423 trial homes: id, house_type, number_of_residents, tou (1 = TOU user, 0 = control);
- consumption_data.zip -> consumption_data/<id>/<YYYYMM>.csv: trial homes, headerless rows "stamp, hour-of-day, Wh";
- non_tou.csv.gz: rows "dt, c (kWh), consumer_id" of 3,337 Looop customers in Tokyo who did not take part;
- temperature_Tokyo.csv, holiday_Japan.csv, web_info.csv (web-app engagement of TOU users): not used (weather comes
  from ERA5 like every other dataset; holidays are a card matter; engagement is meter-side behaviour of the trial).

Outputs (data/processed/camsl/): households.jsonl (trial homes with their two survey answers, and non-participants with
none), hourly.parquet (home, date, hour, kwh: complete local clock hours only), summary.json.

Units and time (checked on the data):
- trial homes: Wh per half hour. The repository notebook plots the values as "Consumption [Wh]"; they come in 100 Wh
  steps (the meter register's 0.1 kWh) in 92% of homes (10 Wh in a few); median 6.5 kWh/day; 3.5 kWh/day for one person
  and 13.9 for five, about what Japanese homes of those sizes use;
- non-participants: kWh per half hour, 0.01 kWh steps. 91 of their ids are trial homes, and for those the two files
  agree reading by reading (correlation 1.0, equal means), so the two units are consistent; those 91 come from the
  trial files only;
- clock: Japan Standard Time, no daylight saving. A stamp is the START of its half hour: the hour column runs 0.0-23.5,
  every day has stamps 00:00-23:30, and the paper numbers the half hours "from 0 (midnight) to 47 (23:30)". An hour is
  kept only when both of its half hours are present.
- house_type: 1 = detached house, 2 = flat (apartment). The codes are not documented; the paper lists the two types in
  this order ("detached, flat"), and code 1 holds the larger households (71 of 521 live alone, against 497 of 902 for
  code 2). (ASSUMPTION, inferred.)

Decisions (ASSUMPTIONS are marked):
- The TOU trial: TOU users paid 35 JPY/kWh at 14:00-22:00 on weekdays and 20 JPY/kWh otherwise from 1 July to
  30 September 2018 (flat 26 JPY/kWh before and after), with a web app, daily e-mails and points for cutting peak use
  (paper Tables 1-2). Their readings in that window are written, but no task uses them (tasks.usable); the 400 controls
  and the non-participants stayed on the flat tariff throughout.
- device_region "JP": the library's Tokyo 100 V stock (CREST takes its UK database).
- Coordinates: central Tokyo (the dataset gives no location beyond "Tokyo").
- meta.exclude names homes the evaluation leaves out, with the reason (no exclusion reads the shape of the load except
  the solar test):
  "possible rooftop solar": in June-August more than 60% of the 11:00-14:00 half hours read zero, at least 20 points more
  than in December-February (a meter that nets solar export reads zero at sunny midday; 7 trial homes);
  "mostly empty": median complete day under 0.5 kWh (a third of a small fridge's year; ASSUMPTION, as for GoiEner);
  "no complete day";
  "non-participant, no survey" (decision): the benchmark uses the 1,423 trial homes, which record household
  size and dwelling type; the 3,246 non-participants record nothing and are kept on disk as a later no-survey set
  (remove this reason and rebuild the tasks to use them).
  The statistics behind them are meter-derived and go to meter_checks.jsonl (schema.METER_KEYS), never to the planner.

    python -m pvs.data.camsl
"""
import json
import zipfile
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from pvs import paths
from pvs.data import weather as WX
from pvs.data.schema import Dwelling, Household, Member, write_households

RAW = paths.RAW / "camsl"
PUBLIC = RAW / "extracted" / "public"
OUT = paths.PROCESSED / "camsl"
LAT, LON = 35.69, 139.69                                # central Tokyo (Shinjuku)
TZ = "Asia/Tokyo"
TOU_START, TOU_END = "2018-07-01", "2018-09-30"
HOUSE_TYPE = {1: ("detached", "a detached house"), 2: ("apartment", "a flat (apartment) in a larger building")}
EMPTY_KWH_DAY = 0.5
SOLAR_ZERO_SHARE, SOLAR_MARGIN = 0.6, 0.2
WORKERS = 32


def unpack():
    if not (PUBLIC / "consumption_data").is_dir():
        with zipfile.ZipFile(RAW / "public.zip") as z:
            z.extractall(RAW / "extracted", members=[n for n in z.namelist() if not n.startswith("__MACOSX")
                                                     and not n.endswith(".DS_Store")])
        with zipfile.ZipFile(PUBLIC / "consumption_data.zip") as z:
            z.extractall(PUBLIC, members=[n for n in z.namelist() if not n.endswith(".DS_Store")])


def half_hours_trial(home):
    """Half-hour kWh of one trial home: DataFrame stamp (local, naive), kwh."""
    files = sorted((PUBLIC / "consumption_data" / str(home)).glob("*.csv"))
    frame = pd.concat([pd.read_csv(f, header=None, names=["stamp", "hour", "wh"]) for f in files])
    frame["stamp"] = pd.to_datetime(frame["stamp"])
    return pd.DataFrame({"stamp": frame["stamp"], "kwh": frame["wh"] / 1000.0})


def hourly_and_checks(job):
    """Complete local clock hours, and the meter checks, of one home's half-hour readings."""
    home, half = job
    half = half.dropna(subset=["kwh"])
    half = half[half["kwh"] >= 0].drop_duplicates("stamp")
    hour = half["stamp"].dt.floor("h")
    grouped = half.groupby(hour)["kwh"].agg(["sum", "size"])
    grouped = grouped[grouped["size"] == 2]
    hourly = pd.DataFrame({"home": home, "date": grouped.index.date, "hour": grouped.index.hour.astype(np.int8),
                           "kwh": grouped["sum"].to_numpy(np.float32)})
    complete = hourly.groupby("date")["hour"].transform("size") == 24
    days = hourly[complete].groupby("date")["kwh"].sum()
    month, slot = half["stamp"].dt.month, half["stamp"].dt.hour * 2 + half["stamp"].dt.minute // 30
    midday = slot.between(22, 27)
    zero = lambda m: float((half.loc[midday & m, "kwh"] == 0).mean()) if (midday & m).any() else float("nan")  # noqa: E731
    checks = {"complete_days": int(len(days)), "median_day_kwh": round(float(days.median()), 3) if len(days) else None,
              "summer_midday_zero_share": round(zero(month.isin([6, 7, 8])), 3),
              "winter_midday_zero_share": round(zero(month.isin([12, 1, 2])), 3),
              "first": str(half["stamp"].min().date()), "last": str(half["stamp"].max().date())}
    return home, hourly, checks


def exclusions(checks):
    reasons = []
    s, w = checks["summer_midday_zero_share"], checks["winter_midday_zero_share"]
    if s == s and w == w and s > SOLAR_ZERO_SHARE and s >= w + SOLAR_MARGIN:
        reasons.append("possible rooftop solar")
    if not checks["complete_days"]:
        reasons.append("no complete day")
    elif checks["median_day_kwh"] < EMPTY_KWH_DAY:
        reasons.append("mostly empty")
    return reasons


def household(source_id, info=None):
    facts = ["place: Tokyo, Japan (the dataset gives no finer location)",
             "electricity retailer: Looop Inc., a new entrant after Japan's 2016 retail deregulation; one price all day "
             "(26 JPY/kWh) for these readings"]
    kwargs = {}
    if info is not None:
        n = int(info["number_of_residents"])
        kind, text = HOUSE_TYPE[int(info["house_type"])]
        facts += [f"{n}{' or more' if n >= 5 else ''} {'person lives' if n == 1 else 'people live'} here; ages, jobs "
                  "and routines are not recorded",
                  f"the home is {text}",
                  "appliances, floor area, heating, cooling and hot-water systems are not recorded"]
        kwargs = {"n_people": n, "members": [Member(id=f"P{i + 1}") for i in range(n)], "dwelling": Dwelling(type=kind)}
        group = "tou_user" if int(info["tou"]) == 1 else "control"
    else:
        facts += ["household members, dwelling and appliances are not recorded"]
        group = "non_participant"
    return Household(id=f"camsl:{source_id}", dataset="camsl", source_id=str(source_id), country="Japan", region="Tokyo",
                     timezone=TZ, latitude=LAT, longitude=LON, device_region="JP", facts=facts,
                     meta={"weather": WX.name_for(LAT, LON), "group": group, "tou_user": group == "tou_user",
                           "tou_window": [TOU_START, TOU_END] if group == "tou_user" else None, "exclude": []}, **kwargs)


def main():
    unpack()
    info = pd.read_csv(PUBLIC / "customer_info.csv", index_col=0).set_index("id")
    trial = sorted(int(h) for h in info.index)
    with ProcessPoolExecutor(WORKERS) as pool:
        jobs = ((h, half_hours_trial(h)) for h in trial)
        results = list(pool.map(hourly_and_checks, jobs, chunksize=4))
    raw = pd.read_csv(PUBLIC / "non_tou.csv.gz", index_col=0, dtype={"c": "float32", "consumer_id": "int64"},
                      parse_dates=["dt"])
    raw = raw[~raw["consumer_id"].isin(info.index)]           # the 91 trial homes repeated in this file
    others = sorted(raw["consumer_id"].unique())
    groups = raw.groupby("consumer_id")
    with ProcessPoolExecutor(WORKERS) as pool:
        jobs = ((h, pd.DataFrame({"stamp": g["dt"], "kwh": g["c"].astype(float)})) for h, g in groups)
        results += list(pool.map(hourly_and_checks, jobs, chunksize=8))
    homes, frames, reasons = [], [], {}
    for home, hourly, checks in results:
        h = household(home, info.loc[home] if home in info.index else None)
        h.meta["checks"] = checks
        h.meta["exclude"] = exclusions(checks)
        if h.meta["group"] == "non_participant":
            h.meta["exclude"].append("non-participant, no survey")
        for r in h.meta["exclude"]:
            reasons[r] = reasons.get(r, 0) + 1
        homes.append(h)
        frames.append(hourly.assign(home=h.id))
    homes.sort(key=lambda h: h.id)
    OUT.mkdir(parents=True, exist_ok=True)
    write_households(homes, OUT / "households.jsonl")
    table = pd.concat(frames, ignore_index=True)
    table["home"] = table["home"].astype("category")
    table.to_parquet(OUT / "hourly.parquet", index=False)
    summary = {"homes": len(homes), "trial": len(trial), "non_participants": len(others),
               "groups": pd.Series([h.meta["group"] for h in homes]).value_counts().to_dict(),
               "excluded": reasons, "usable": sum(not h.meta["exclude"] for h in homes),
               "hours": len(table), "first": str(table["date"].min()), "last": str(table["date"].max()),
               "median_day_kwh": round(float(np.nanmedian([h.meta["checks"]["median_day_kwh"] or np.nan for h in homes])), 3)}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
