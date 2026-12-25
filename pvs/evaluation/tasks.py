"""Evaluation tasks: one per home x season x day type, with the measured target and the dates every method simulates.

- Eligible days: complete days (all 24 hours) of the day type in the season, inside the dataset's usable period (CER:
  the 2009 benchmark period for every home and 2010 only for the control group; eMARC: before the first COVID-19 curfew).
  A day with zero import in every reading is not eligible: a lived-in home with a fridge never reads zero all day, so
  the meter was off or the home empty.
- A task whose measured mean day is under half the label energy of the cold appliances its survey recorded is dropped:
  the meter then does not record the household the survey describes (vacant, or supplied another way).
- A task needs at least MIN_DAYS eligible days. Target = the hour-wise mean over all of them.
- Simulated dates: SIM_DAYS of those dates, drawn with a seed fixed per task, so every method simulates the same real
  dates with the same weather.
- Weather of each date in local clock time; cold mains water = mean air temperature of the previous 30 days, clipped to
  5-30 C (ASSUMPTION).

scripts/prepare_data.py writes the tasks of a dataset.
"""
import json
import zlib
from datetime import date

import numpy as np
import pandas as pd

from pvs.data import weather as WX
from pvs.data.schema import read_households
from pvs.paths import PROCESSED

MIN_DAYS, SIM_DAYS = 20, 15
SEASONS = {
    "temperate_north": {12: "Winter", 1: "Winter", 2: "Winter", 3: "Spring", 4: "Spring", 5: "Spring", 6: "Summer",
                        7: "Summer", 8: "Summer", 9: "Autumn", 10: "Autumn", 11: "Autumn"},
    "india_imd": {1: "Winter", 2: "Winter", 3: "Summer", 4: "Summer", 5: "Summer", 6: "Monsoon", 7: "Monsoon",
                  8: "Monsoon", 9: "Monsoon", 10: "Post-monsoon", 11: "Post-monsoon", 12: "Post-monsoon"},
    # Sri Lanka Department of Meteorology: north-east monsoon, first inter-monsoon, south-west monsoon, second inter-monsoon
    "srilanka": {12: "NE-monsoon", 1: "NE-monsoon", 2: "NE-monsoon", 3: "Inter-monsoon-1", 4: "Inter-monsoon-1",
                 5: "SW-monsoon", 6: "SW-monsoon", 7: "SW-monsoon", 8: "SW-monsoon", 9: "SW-monsoon",
                 10: "Inter-monsoon-2", 11: "Inter-monsoon-2"},
    # Pakistan Meteorological Department: winter, spring, summer (pre-monsoon), monsoon, post-monsoon (autumn)
    "pakistan": {12: "Winter", 1: "Winter", 2: "Winter", 3: "Spring", 4: "Spring", 5: "Summer", 6: "Summer",
                 7: "Monsoon", 8: "Monsoon", 9: "Monsoon", 10: "Post-monsoon", 11: "Post-monsoon"},
    # Kenya: bimodal rains (long rains Mar-May, short rains Oct-Dec) with two dry seasons (ASSUMPTION for every site)
    "kenya": {1: "Dry-JF", 2: "Dry-JF", 3: "Long-rains", 4: "Long-rains", 5: "Long-rains", 6: "Dry-JJAS", 7: "Dry-JJAS",
              8: "Dry-JJAS", 9: "Dry-JJAS", 10: "Short-rains", 11: "Short-rains", 12: "Short-rains"},
    # Uruguay and the rest of the temperate Southern Hemisphere: meteorological seasons
    "temperate_south": {12: "Summer", 1: "Summer", 2: "Summer", 3: "Autumn", 4: "Autumn", 5: "Autumn", 6: "Winter",
                        7: "Winter", 8: "Winter", 9: "Spring", 10: "Spring", 11: "Spring"},
    # southern Nigeria: wet season Apr-Oct, dry season Nov-Mar (harmattan Dec-Feb) (ASSUMPTION for every site)
    "nigeria": {11: "Dry", 12: "Dry", 1: "Dry", 2: "Dry", 3: "Dry", 4: "Wet", 5: "Wet", 6: "Wet", 7: "Wet", 8: "Wet",
                9: "Wet", 10: "Wet"},
}
SEASON_TABLE = {"cer": "temperate_north", "ideal": "temperate_north", "emarc": "india_imd", "goiener": "temperate_north",
            "reconsl": "srilanka", "ceew": "india_imd", "precon": "pakistan", "minigrid_ke": "kenya", "minigrid_ng": "nigeria",
            "camsl": "temperate_north", "ecd_uy": "temperate_south", "delm_za": "temperate_south"}
SPARSE = {"reconsl"}        # meters with many missing readings: eligibility by valid readings per hour, not complete days
COVID_CURFEW = date(2020, 3, 22)
UY_EMERGENCY = date(2020, 3, 13)        # Uruguay's COVID-19 health emergency (pvs/data/ecd_uy.py)
COLD_DEVICES = ("fridge", "freezer_upright", "freezer_chest", "fridge_freezer")
COLD_FLOOR = 0.5            # a task whose mean day is under half its recorded cold appliances' label energy is dropped


def cold_kwh_day(household):
    """Daily label energy of the cold appliances the survey recorded (0 when none were recorded)."""
    from pvs.engine.simulate import device
    return sum(device(household, k, household.device_region).annual_kwh / 365 * household.devices[k]
               for k in COLD_DEVICES if household.devices.get(k))


def usable(dataset, household, day):
    if household.meta.get("exclude"):
        return False
    if dataset == "cer":
        return household.meta["control"] or day <= date.fromisoformat(household.meta["benchmark_end"])
    if dataset in ("emarc", "ceew"):
        return day < COVID_CURFEW                       # India's first COVID-19 curfew; later dates are lockdown life
    if dataset == "ecd_uy":
        return day < UY_EMERGENCY
    if dataset == "camsl" and household.meta.get("tou_window"):
        start, end = (date.fromisoformat(d) for d in household.meta["tou_window"])
        return not start <= day <= end                  # the TOU trial's tariff, app and e-mails (pvs/data/camsl.py)
    return True


def build(dataset):
    households = {h.id: h for h in read_households(PROCESSED / dataset / "households.jsonl")}
    hourly = pd.read_parquet(PROCESSED / dataset / "hourly.parquet")
    hourly["date"] = pd.to_datetime(hourly["date"]).dt.date
    if dataset in SPARSE:
        days = hourly.pivot_table(index=["home", "date"], columns="hour", values="kwh").reindex(columns=range(24)).reset_index()
    else:
        complete = hourly.groupby(["home", "date"])["hour"].transform("size") == 24
        days = hourly[complete].pivot_table(index=["home", "date"], columns="hour", values="kwh").reset_index()
    days = days[np.nansum(days[list(range(24))].to_numpy(float), axis=1) > 0]   # no import all day: meter off or vacant
    seasons = SEASONS[SEASON_TABLE[dataset]]
    days["season"] = [seasons[d.month] for d in days["date"]]
    days["day_type"] = np.where([d.weekday() < 5 for d in days["date"]], "weekday", "weekend")
    days = days[[usable(dataset, households[h], d) for h, d in zip(days["home"], days["date"])]]
    tasks, day_rows = [], []
    for (home, season, day_type), g in days.groupby(["home", "season", "day_type"]):
        profile = g[list(range(24))].to_numpy()
        if len(g) < MIN_DAYS or (dataset in SPARSE and (np.isfinite(profile).sum(axis=0) < MIN_DAYS).any()):
            continue
        cold = cold_kwh_day(households[home])
        if cold and np.nanmean(profile, axis=0).sum() < COLD_FLOOR * cold:
            continue                                     # meters less than its own fridge could use: not this household
        task_id = f"{home}|{season}|{day_type}"
        rng = np.random.default_rng(zlib.crc32(task_id.encode()))
        sim = sorted(rng.choice(g["date"].to_numpy(), size=SIM_DAYS, replace=False))
        tasks.append({"task_id": task_id, "home": home, "season": season, "day_type": day_type, "n_days": len(g),
                      "measured": np.nanmean(profile, axis=0).tolist(), "sim_dates": [d.isoformat() for d in sim]})
        day_rows.append(g.assign(task_id=task_id))
    out = PROCESSED / dataset
    pd.DataFrame(tasks).to_json(out / "tasks.jsonl", orient="records", lines=True)
    pd.concat(day_rows).to_parquet(out / "task_days.parquet", index=False)
    counts = pd.DataFrame(tasks).groupby(["season", "day_type"]).size()
    summary = {"dataset": dataset, "tasks": len(tasks), "homes": len({t["home"] for t in tasks}),
               "by_season_daytype": {f"{s}|{d}": int(n) for (s, d), n in counts.items()}}
    (out / "tasks_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def load(dataset):
    return pd.read_json(PROCESSED / dataset / "tasks.jsonl", lines=True)


def weather_for(household, dates):
    """{date: DayWeather} in the household's local clock time."""
    from pvs.engine.simulate import DayWeather
    frame = WX.load(WX.name_for(household.latitude, household.longitude))
    local = frame.set_index("time_utc").tz_convert(household.timezone)
    local["date"] = local.index.date
    local["hour"] = local.index.hour
    daily_mean = local.groupby("date")["temperature_c"].mean()
    humidity = local.groupby("date")["humidity_pct"].mean() if "humidity_pct" in local else None
    running = daily_mean.rolling(30, min_periods=10).mean().shift(1)
    out = {}
    for d in dates:
        d = date.fromisoformat(d) if isinstance(d, str) else d
        day = local[local["date"] == d].groupby("hour")[["temperature_c", "ghi_wm2"]].mean().reindex(range(24)).interpolate(limit_direction="both")
        cold = float(np.clip(running.get(d, daily_mean.get(d)), 5.0, 30.0))
        out[d] = DayWeather(temperature_c=day["temperature_c"].to_numpy(), ghi_wm2=day["ghi_wm2"].to_numpy(),
                            daily_mean_c=float(daily_mean[d]), cold_water_c=cold,
                            humidity_pct=float(humidity[d]) if humidity is not None and d in humidity.index else None)
    return out

