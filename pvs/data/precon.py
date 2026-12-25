"""PRECON, Pakistan Residential Electricity Consumption, Lahore 2018-19 (LUMS Energy Informatics Group; Nadeem and Arshad,
e-Energy 2019, doi:10.1145/3307772.3328317; downloaded through the group's access form).

Inputs (data/raw/precon/): Metadata.csv (one row per house: property area in sq ft, floors, build year, ceiling height
and insulation, rooms by type, connection type, people by age group and by residence, appliance counts) and PRECON.zip,
unpacked to extracted/House<n>.csv: one row per minute, Date_Time, Usage_kW (whole house, the main circuit breaker) and
the sub-circuits monitored in that house (AC_*_kW, UPS_kW, Kitchen_kW, Refrigerator_kW, WP_kW water pump, WD_kW water
dispenser, ...), each the average kW over the minute (paper, section 4).

Outputs (data/processed/precon/):
- households.jsonl: the 42 houses;
- hourly.parquet: home, date, hour, kwh = mean of the hour's 60 Usage_kW values (mean kW x 1 h), local clock hour;
  an hour is kept only when all 60 minutes are usable; study year 2018-06-01 to 2019-05-31 only (House30's file
  starts 2018-01-01, before the study and before the Lahore weather series);
- appliances_hourly.parquet: home, date, hour, channel (source column), kind, kwh: every sub-circuit column as hourly
  kWh under the same rules, for later validation (never shown to a method);
- outages.parquet: home, start, minutes, kind (outage | no_data | low_steady), level_kw: every meter-off run found;
- summary.json.

Checks (from the data):
- units: Usage_kW is the whole house: the sub-circuit columns never sum to more than it (0.000% of live minutes in
  every house with sub-circuits; House28 0.013%), and the 1-minute values are kW (house means 0.3-2.4 kW, maxima
  3.5-19 kW, plausible for 1- and 3-phase supplies);
- time: Pakistan Standard Time (UTC+5, no daylight saving in 2018-19), local clock: in Jun-Aug the AC channels peak at
  23:00-01:00 and are lowest at 10:00 (night cooling in bedrooms); in Dec-Jan the load rises steepest at 06:04 and at
  17:08, when ERA5 irradiance in local time falls below 60 W/m2 (sunset about 17:20); every file is a regular
  1-minute series starting at 00:00 with no repeated or missing stamps (House35: 11 days of NaN, 2019-01-02..12).

Load shedding and meter-off minutes. The eGauge meter is powered from the mains, so it is off whenever the supply is
off (paper, section 3); the released files have no gaps, and a meter-off period appears as a run in which every column
is constant: the energy registered across the gap (about one minute of the load before it) spread evenly, printed as
e.g. 0.0008 kW, or alternating 0.0000/0.0001 kW. The runs are grid outages: one-hour runs start and end mostly at
:14-:16 past the hour (the scheduled load-shedding blocks), 80% of them start within 3 minutes of a run in another
house, and on 2018-07-03 (record monsoon rain in Lahore) 27 houses have one. Rule (OUTAGE_*): a run of at least 10
minutes in which every column changes by at most 0.00015 kW a minute and stays within a 0.00025 kW band, whose energy
is at most 2.5 minutes of the highest whole-house load in the 3 minutes before it (+0.01 kW-minute). Such a run
shorter than 24 hours is an outage: the grid supplied nothing, so every column is set to 0 kW and the hours are kept.
A steady run of 24 hours or more (or one under 0.01 kW) is treated as missing (meter not installed, not reporting, or
the house shut; mostly weeks of exact zeros). A shorter steady run under 0.01 kW that fails the energy test is kept as
read ("low_steady": an outage after an already idle spell, or a house drawing almost nothing; House12 has many). Short
ambiguous runs (10-15 minutes of a steady low load) can be taken either way; they change an hour by at most about one
minute of load. A day on which the house drew under 0.03 kW on average while supplied (0.72 kWh a day, under the
label energy of one refrigerator, 1.07 kWh) is dropped: the home was empty (EMPTY_KW; only House12, in blocks such as
9-16 June and 19-24 August 2018, around the Eid holidays, at 1-21 W; every other house uses at least 1.06 kWh on every
day of the study year).
What the meter does not see: appliances on a UPS keep running from its battery during an outage, and the battery is
recharged after the supply returns, which the meter records (median UPS-circuit load 0.17 kW in the 30 minutes before
an outage, 0.34 kW in the 30 minutes after, 0.21 kW 1-2 hours after). Generators are mentioned in the paper but not
recorded per house; nothing in the data shows one (every house has outages, 0.2-1.5 hours a day).

Household records, from Metadata.csv only (nothing derived from the meter data):
- members: Adults_14_to_60 as adults A1.. (age band 14-60), Seniors as further adults (age band 60+), Children_0_to_13
  as children C1.. (PRECON's children are under 14, not under 15). Houses 23 and 34 give totals that disagree with
  their age groups; members follow the age groups and the facts quote every count;
- dwelling: Property_Area_sqft is the plot (every value is a whole number of marla, 272.25 sq ft), not the covered
  floor area, so floor_area_m2 is left unrecorded (the engine then estimates it from the rooms) and the plot is a fact.
  Floors, rooms (bedrooms + living + drawing rooms + kitchens) and build year as recorded;
- devices: AC -> air_conditioner, refrigerators -> fridge, washing machines -> washing_machine, fans -> ceiling_fan
  (ASSUMPTION: the survey counts fans of every kind; ceiling fans are the usual kind), water pumps -> water_pump,
  electric heaters -> plugin_heater, irons -> iron, UPS -> inverter_ups; lighting devices -> light_points (0 is taken
  as not recorded). Water dispensers and electronic devices (phones, tablets, laptops and similar) have no library
  key and are facts only;
- device_region "IN" (ASSUMPTION: the Indian appliance stock is the nearest in the library to Pakistan's).

    python -m pvs.data.precon
"""
import json
import zipfile

import numpy as np
import pandas as pd

from pvs import paths
from pvs.data.schema import Dwelling, Household, Member, Systems, write_households

RAW = paths.RAW / "precon"
EXTRACTED = RAW / "extracted"
OUT = paths.PROCESSED / "precon"
LAHORE = (31.52, 74.36)                       # pvs/data/weather.py "lahore"
FIRST_DAY, LAST_DAY = pd.Timestamp("2018-06-01"), pd.Timestamp("2019-05-31")
SQFT_M2, MARLA_SQFT = 0.092903, 272.25
OUTAGE_STEP_KW = 0.00015                      # largest change a minute inside a meter-off run (rounding of the spread)
OUTAGE_BAND_KW = 0.00025                      # largest range of a column over the whole run
OUTAGE_MIN_MINUTES = 10
OUTAGE_LOW_KW = 0.01
OUTAGE_ENERGY_MINUTES = 2.5                   # energy of the run <= this many minutes of the load just before it
NO_DATA_MINUTES = 24 * 60
EMPTY_KW = 0.03                               # mean load of a day while supplied (0.72 kWh/day): under it the home was empty
DEVICES = {"No_of_ACs": "air_conditioner", "No_of_Refrigerators": "fridge", "No_of_WashingMachines": "washing_machine",
           "No_of_Fans": "ceiling_fan", "No_of_Water_Pumps": "water_pump", "No_of_Electric_Heaters": "plugin_heater",
           "No_of_Irons": "iron", "No_of_UPS": "inverter_ups"}
LABELS = {"air_conditioner": ("air conditioner", "air conditioners"), "fridge": ("refrigerator", "refrigerators"),
          "washing_machine": ("washing machine", "washing machines"), "ceiling_fan": ("fan", "fans"),
          "water_pump": ("water pump", "water pumps"), "plugin_heater": ("electric heater", "electric heaters"),
          "iron": ("iron", "irons"), "inverter_ups": ("UPS (inverter with battery)", "UPS units (inverters with battery)")}
CONNECTION = {"1 phase": "single-phase", "2 phase": "two-phase", "3 phase": "three-phase",
              "3 single phase meters": "three single-phase meters"}


def _n(value):
    return None if pd.isna(value) else int(value)


def _count(n, one, many):
    return f"no {many}" if n == 0 else f"{n} {one if n == 1 else many}"


def metadata():
    m = pd.read_csv(RAW / "Metadata.csv")
    m.columns = [" ".join(c.split()).replace("No_of _", "No_of_") for c in m.columns]
    m["Ceiling_Insulation"] = m["Ceiling_Insulation"].str.strip()
    return m


def households():
    out = []
    for _, r in metadata().iterrows():
        sid = r["Website Name"].replace(" ", "")
        adults, children, seniors = int(r["Adults_14_to_60"]), int(r["Children_0_to_13"]), int(r["Seniors"])
        total, permanent, temporary = int(r["No_of_People"]), int(r["Permanent_Residents"]), int(r["Temporary_Residents"])
        members = [Member(id=f"A{i + 1}", group="adult", age_band="14-60") for i in range(adults)] + \
                  [Member(id=f"A{adults + i + 1}", group="adult", age_band="60+", note="senior citizen") for i in range(seniors)] + \
                  [Member(id=f"C{i + 1}", group="child", age_band="0-13") for i in range(children)]
        groups = (f"{_count(adults, 'adult', 'adults')} aged 14-60, {_count(seniors, 'senior', 'seniors')} over 60 and "
                  f"{_count(children, 'child', 'children')} aged 0-13")
        facts = [f"{total} people live here: {groups}" if adults + seniors + children == total else
                 f"the survey gives {total} people in total, but its age groups add up to {adults + seniors + children}: {groups}"]
        facts.append(f"{_count(permanent, 'permanent resident', 'permanent residents')} and "
                     f"{_count(temporary, 'temporary resident', 'temporary residents')} (temporary residents live away for "
                     "part of the year, e.g. for work or studies)")
        facts.append("place: Lahore, Punjab, Pakistan (urban)")
        facts.append("the household owns the home (PRECON chose owner-occupied homes)")
        rooms = {k: _n(r[c]) for k, c in (("bedrooms", "Bedrooms"), ("living rooms", "Livingrooms"),
                                          ("drawing rooms", "Drawingrooms"), ("kitchens", "Kitchen"))}
        detail = ", ".join(f"{n} {k[:-1] if n == 1 else k}" for k, n in rooms.items() if n is not None)
        floors, year = int(r["No_of_Floors"]), int(r["Building_Year"])
        facts.append(f"house built in {year}, {_count(floors, 'floor', 'floors')}, {int(r['Total_No_of_Rooms'])} rooms"
                     + (f" ({detail})" if detail else ""))
        sqft = float(r["Property_Area_sqft"])
        area = round(sqft * SQFT_M2, 1)
        facts.append(f"plot (property) area {sqft:.0f} sq ft ({sqft / MARLA_SQFT:.3g} marla, about {area:.0f} m2); "
                     "the covered floor area is not recorded")
        facts.append(f"ceiling height {r['Ceiling_Height_ft']:g} ft")
        insulated = r["Ceiling_Insulation"] == "Yes"
        facts.append("the ceiling has heat insulation" if insulated else "the ceiling has no heat insulation")
        facts.append(f"electricity connection: {CONNECTION[r['Connection_Type'].strip()]}")
        devices = {key: int(r[col]) for col, key in DEVICES.items() if pd.notna(r[col])}
        owned = ", ".join(_count(n, *LABELS[k]) for k, n in devices.items() if n)
        facts.append(f"appliances recorded: {owned or 'none'}")
        if devices.get("ceiling_fan"):
            facts.append(f"{_count(devices['ceiling_fan'], 'fan', 'fans')} of any kind (the survey does not record the type)")
        dispensers, electronics = int(r["No_of_Water_Dispensers"]), int(r["No_of_Electronic_Devices"])
        facts.append(_count(dispensers, "water dispenser", "water dispensers"))
        facts.append(f"{_count(electronics, 'electronic device', 'electronic devices')} (phones, tablets, laptops and similar)")
        lights = int(r["No_of_Lighting_Devices"])
        if lights:
            facts.append(f"{_count(lights, 'lighting device', 'lighting devices')} (lamps and tube lights)")
        facts.append("the survey did not ask about water heating, cooking fuel, gas heaters, kitchen appliances or TVs "
                     "(TVs may be among the electronic devices)")
        out.append(Household(
            id=f"precon:{sid}", dataset="precon", source_id=sid, country="Pakistan", region="Lahore",
            timezone="Asia/Karachi", latitude=LAHORE[0], longitude=LAHORE[1], device_region="IN",
            n_people=len(members), members=members,
            dwelling=Dwelling(floor_area_m2=None, rooms=int(r["Total_No_of_Rooms"]), bedrooms=rooms["bedrooms"],
                              year_built=year, storeys=floors),
            systems=Systems(space_heating=["plugin_electric"] if devices.get("plugin_heater") else []),
            devices=devices, light_points=lights or None, facts=facts,
            meta={"exclude": [], "weather": "lahore", "floor_area_source": "not recorded (the survey's area is the plot)",
                  "plot_area_sqft": sqft, "plot_marla": round(sqft / MARLA_SQFT, 2), "ceiling_height_ft": float(r["Ceiling_Height_ft"]),
                  "ceiling_insulation": insulated, "connection": r["Connection_Type"].strip(), "n_people_answer": total,
                  "permanent_residents": permanent, "temporary_residents": temporary, "water_dispensers": dispensers,
                  "electronic_devices": electronics, "lighting_devices": lights}))
    return out


def channel_kind(column):
    c = column.upper()
    for prefix, kind in (("NON_UPS", "non_ups_circuits"), ("UPS", "ups_input"), ("AC", "air_conditioner"),
                         ("W_AC", "air_conditioner"), ("KITCHEN", "kitchen_circuit"), ("REFRIGERATOR", "fridge"),
                         ("REGRIGERATOR", "fridge"), ("FREEZER", "freezer"), ("WP", "water_pump"),
                         ("WD", "water_dispenser"), ("LAUNDARY", "laundry_circuit"), ("BR_", "room_circuit"),
                         ("LR_", "room_circuit")):
        if c.startswith(prefix):
            return kind
    raise ValueError(f"unknown PRECON channel {column}")


def _runs(mask):
    edges = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    starts = np.flatnonzero(edges == 1)
    return starts, np.flatnonzero(edges == -1) - starts


def meter_off(values):
    """[(first minute, minutes, level kW, kind)] of the runs in which the meter recorded nothing (see the docstring)."""
    usage = values[:, 0]
    flat = np.zeros(len(usage), bool)
    with np.errstate(invalid="ignore"):
        flat[1:] = (np.abs(np.diff(values, axis=0)) <= OUTAGE_STEP_KW).all(axis=1)
    out = []
    for a, n in zip(*_runs(flat)):
        start, length = a - 1, n + 1            # the run's first minute differs from the minute before it
        if length < OUTAGE_MIN_MINUTES:
            continue
        seg = values[start:start + length]
        level = float(seg[:, 0].mean())
        before = float(usage[max(0, start - 3):start].max()) if start > 0 else 0.0
        steady = bool((seg.max(axis=0) - seg.min(axis=0) <= OUTAGE_BAND_KW).all())
        if length >= NO_DATA_MINUTES and (steady or level <= OUTAGE_LOW_KW):
            out.append((int(start), int(length), level, "no_data"))
        elif steady and level * length <= OUTAGE_ENERGY_MINUTES * before + 0.01:
            out.append((int(start), int(length), level, "outage"))
        elif steady and level <= OUTAGE_LOW_KW:
            out.append((int(start), int(length), level, "low_steady"))     # off, or a house drawing nothing: kept as read
    return out


def extract():
    if not (EXTRACTED / "House1.csv").exists():
        with zipfile.ZipFile(RAW / "PRECON.zip") as z:
            z.extractall(EXTRACTED)


def read_house(source_id):
    df = pd.read_csv(EXTRACTED / f"{source_id}.csv")
    if list(df.columns[:2]) != ["Date_Time", "Usage_kW"]:
        raise ValueError(f"{source_id}: unexpected columns {list(df.columns[:2])}")
    df["Date_Time"] = pd.to_datetime(df["Date_Time"], format="%Y-%m-%d %H:%M:%S")
    step = df["Date_Time"].diff().dropna()
    if (step != pd.Timedelta(minutes=1)).any() or df["Date_Time"].iloc[0] != df["Date_Time"].iloc[0].normalize():
        raise ValueError(f"{source_id}: not a regular 1-minute series starting at midnight")
    if (df.iloc[:, 1:] < 0).any().any():
        raise ValueError(f"{source_id}: negative kW")
    return df


def house_hourly(household):
    """Hourly whole-house and sub-circuit kWh of one house, its meter-off runs and counts."""
    df = read_house(household.source_id)
    columns = list(df.columns[1:])
    values = df[columns].to_numpy(float, copy=True)
    runs = meter_off(values)
    outage = np.zeros(len(values), bool)
    for start, length, _, kind in runs:
        if kind == "outage":
            values[start:start + length] = 0.0
            outage[start:start + length] = True
        elif kind == "no_data":
            values[start:start + length] = np.nan
    day = df["Date_Time"].dt.normalize().to_numpy()
    live = pd.Series(np.where(outage, np.nan, values[:, 0])).groupby(day).mean()
    empty = live.index[live < EMPTY_KW]                   # the home was empty: drop the day
    values[np.isin(day, empty.to_numpy())] = np.nan
    keep = ((df["Date_Time"] >= FIRST_DAY) & (df["Date_Time"] < LAST_DAY + pd.Timedelta(days=1))).to_numpy()
    stamps = df["Date_Time"][keep]
    frame = pd.DataFrame(values[keep], columns=columns, index=stamps.to_numpy())
    grouped = frame.groupby(stamps.dt.floor("h").to_numpy())
    mean, count = grouped.mean(), grouped.count()
    whole = mean.loc[count["Usage_kW"] == 60, "Usage_kW"]
    hourly = pd.DataFrame({"home": household.id, "date": whole.index.date, "hour": whole.index.hour.astype(np.int8),
                           "kwh": whole.to_numpy(np.float32)})
    parts = []
    for c in columns[1:]:
        ok = mean.loc[count[c] == 60, c]
        parts.append(pd.DataFrame({"home": household.id, "date": ok.index.date, "hour": ok.index.hour.astype(np.int8),
                                   "channel": c, "kind": channel_kind(c), "kwh": ok.to_numpy(np.float32)}))
    in_study = lambda s: FIRST_DAY <= df["Date_Time"].iloc[s] <= LAST_DAY + pd.Timedelta(hours=23, minutes=59)  # noqa: E731
    events = pd.DataFrame([{"home": household.id, "start": df["Date_Time"].iloc[s], "minutes": n, "kind": k, "level_kw": lv}
                           for s, n, lv, k in runs])
    outage_minutes = sum(n for s, n, _, k in runs if k == "outage" and in_study(s))
    counts = {"outage_events": sum(1 for s, _, _, k in runs if k == "outage" and in_study(s)),
              "outage_minutes_set_to_0": int(outage_minutes),
              "no_data_minutes": int(sum(n for _, n, _, k in runs if k == "no_data")),
              "low_steady_minutes_kept": int(sum(n for s, n, _, k in runs if k == "low_steady" and in_study(s))),
              "empty_days_dropped": [str(d.date()) for d in empty if FIRST_DAY <= d <= LAST_DAY],
              "source_nan_minutes": int(df["Usage_kW"].isna().sum()), "channels": columns[1:]}
    return hourly, pd.concat(parts) if parts else None, events, counts


def main():
    extract()
    hh = households()
    write_households(hh, OUT / "households.jsonl")
    hours, apps, events, per_house = [], [], [], {}
    for h in hh:
        hourly, appliances, runs, counts = house_hourly(h)
        hours.append(hourly)
        if appliances is not None:
            apps.append(appliances)
        events.append(runs)
        per_house[h.source_id] = {**counts, "hours": len(hourly)}
        print(json.dumps({"house": h.source_id, **{k: v for k, v in counts.items() if k != "channels"}, "hours": len(hourly)}), flush=True)
    table = pd.concat(hours, ignore_index=True)
    table.to_parquet(OUT / "hourly.parquet", index=False)
    appliances = pd.concat(apps, ignore_index=True)
    appliances.to_parquet(OUT / "appliances_hourly.parquet", index=False)
    outages = pd.concat(events, ignore_index=True)
    outages.to_parquet(OUT / "outages.parquet", index=False)
    in_study = outages[(outages["kind"] == "outage") & (outages["start"] >= FIRST_DAY) &
                       (outages["start"] < LAST_DAY + pd.Timedelta(days=1))]
    summary = {"households": len(hh), "homes_with_readings": int(table["home"].nunique()), "hours": len(table),
               "first_date": str(table["date"].min()), "last_date": str(table["date"].max()),
               "outage_events": len(in_study), "outage_minutes_set_to_0": int(in_study["minutes"].sum()),
               "outage_hours_per_house_day": round(float(in_study["minutes"].sum()) / 60 / (len(table) / 24), 3),
               "no_data_minutes": int(sum(v["no_data_minutes"] for v in per_house.values())),
               "low_steady_minutes_kept": int(sum(v["low_steady_minutes_kept"] for v in per_house.values())),
               "empty_days_dropped": int(sum(len(v["empty_days_dropped"]) for v in per_house.values())),
               "appliance_channels": int(appliances[["home", "channel"]].drop_duplicates().shape[0]),
               "appliance_hours": len(appliances),
               "outage_rule": {"min_minutes": OUTAGE_MIN_MINUTES, "step_kw": OUTAGE_STEP_KW, "band_kw": OUTAGE_BAND_KW,
                               "low_kw": OUTAGE_LOW_KW, "energy_minutes": OUTAGE_ENERGY_MINUTES,
                               "no_data_minutes": NO_DATA_MINUTES, "empty_day_kw": EMPTY_KW},
               "per_house": per_house}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "per_house"}, indent=2))


if __name__ == "__main__":
    main()
