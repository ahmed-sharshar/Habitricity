"""CER Smart Metering Trial, Ireland 2009-10 (Science Data Bank release, doi:10.57760/sciencedb.17619, CC BY 4.0).

Inputs (data/raw/cer/): the six meter archives File1-6.txt.zip ("meter_id daycode kwh"; daycode = day x 100 + half-hour
slot, day 1 = 2009-01-01, slots 1-48 in Irish clock time, 49-50 only on autumn clock-change days), the residential
pre-trial survey CSV and the allocation file.

Outputs (data/processed/cer/):
- households.jsonl: residential households (allocation code 1) that answered the pre-trial survey;
- hourly.parquet: home, date, hour, kwh; an hour is kept only when both of its half-hours are present; the three
  clock-change days in the trial window (2009-10-25, 2010-03-28, 2010-10-31) are dropped.

Units: the manifest calls each value "electricity consumed during 30 minute interval (in kWh)", but the values behave
like average demand in kW over the half hour, so the energy of a half hour is value x 0.5 (VALUE_TO_KWH):
- the trial's findings report (CER/11/080a, p.59) gives average residential use of 12 kWh a day; summing the values as
  kWh gives 24.4 kWh a day on File1's residential meters, and halving gives 12.2;
- read as kWh per half hour, 37% of residential meters would draw more than 14.5 kW for a whole half hour and the
  largest value (14.36) would mean 28.7 kW, beyond a single-phase domestic supply.
Work that sums the values as kWh reports Irish energy twice as high.

Trial design (meta.tariff_group): group E is the control group; groups A-D and W received time-of-use tariffs and
feedback from 1 January 2010, which changed when they used electricity. meta.benchmark_end marks the last day with no
intervention for those homes, so the measured target can exclude the treated period.

    python -m pvs.data.cer
"""
import csv
import io
import json
import zipfile
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.csv as pacsv

from pvs import paths
from pvs.data.schema import Dwelling, Household, Member, Systems, write_households

RAW = paths.RAW / "cer"
OUT = paths.PROCESSED / "cer"
SURVEY = RAW / "CER_Electricity_Data" / "Survey data - CSV format" / "Smart meters Residential pre-trial survey data.csv"
ALLOCATION = RAW / "CER_Electricity_Documentation" / "SME and Residential allocations.csv"
EPOCH = date(2009, 1, 1)
CLOCK_CHANGE_DAYS = (date(2009, 10, 25), date(2010, 3, 28), date(2010, 10, 31))
BENCHMARK_END = date(2009, 12, 31)            # interventions for tariff groups A-D and W started on 2010-01-01
VALUE_TO_KWH = 0.5                            # a half-hour value is average kW over the half hour (see the docstring)
DUBLIN = (53.35, -6.26)                       # the public release has no location; Dublin weather for every home

AGE_BANDS = {"1": "18-25", "2": "26-35", "3": "36-45", "4": "46-55", "5": "56-65", "6": "65+"}
EMPLOYMENT = {"1": "employee", "2": "self_employed", "3": "self_employed", "4": "unemployed", "5": "unemployed",
              "6": "retired", "7": "carer"}
EMPLOYMENT_TEXT = {"1": "an employee", "2": "self-employed with employees", "3": "self-employed without employees",
                   "4": "unemployed and seeking work", "5": "unemployed and not seeking work", "6": "retired",
                   "7": "a carer looking after a relative or family"}
SOCIAL_CLASS = {"1": "AB (higher or intermediate managerial and professional)", "2": "C1 (supervisory, clerical, junior managerial)",
                "3": "C2 (skilled manual)", "4": "DE (semi-skilled or unskilled manual, or on state benefit)", "5": "F (farmer)"}
HOME_TYPE = {"1": "apartment", "2": "semi_detached", "3": "detached", "4": "terraced", "5": "bungalow"}
HOME_AGE_YEARS = {"1": 3, "2": 7, "3": 20, "4": 50, "5": 100}       # middle of each Q4531 class (ASSUMPTION)
COOKING = {"1": "electric", "2": "gas", "3": "oil", "4": "solid_fuel"}
SHARE = {"1": "none", "2": "about a quarter", "3": "about half", "4": "about three quarters", "5": "all"}
LOADS_PER_DAY = {"1": "less than 1 load a day", "2": "1 load a day", "3": "2 to 3 loads a day", "4": "more than 3 loads a day"}
SHOWER_MINUTES = {"1": "less than 5 minutes", "2": "5-10 minutes", "3": "10-20 minutes", "4": "over 20 minutes"}
USE_TIME = {"1": "less than 30 minutes", "2": "30-60 minutes", "3": "1-2 hours", "4": "over 2 hours"}
SCREEN_HOURS = {"1": "less than 1 hour a day or a few hours a week", "2": "1-3 hours a day", "3": "3-5 hours a day",
                "4": "more than 5 hours a day"}
SPACE = {"Electricity (electric central heating/storage heating)": "electric_storage",
         "Electricity (plug in heaters)": "plugin_electric", "Gas": "gas_boiler", "Oil": "oil_boiler",
         "Solid fuel": "solid_fuel", "Renewable (e.g. solar)": "renewable", "Other": "other"}
WATER = {"Central heating system": "boiler", "Electric (immersion)": "electric_immersion",
         "Electric (instantaneous heater)": "electric_instant", "Gas": "gas", "Oil": "oil",
         "Solid fuel boiler": "solid_fuel", "Renewable (e.g. solar)": "solar", "Other": "other"}
# Q49002 item -> device key; answer code k means k - 1 devices ("more than 2" coded 4 -> 3)
DEVICE_ITEMS = {"Washing machine": "washing_machine", "Tumble dryer": "tumble_dryer", "Dishwasher": "dishwasher",
                "Electric shower (instant)": "electric_shower", "Electric shower (electric pumped from hot tank)": "pumped_shower",
                "Electric heater (plug-in convector heaters)": "plugin_heater", "Stand alone freezer": "freezer_upright",
                "A water pump or electric well pump or pressurised water system": "water_pump",
                "Immersion": "immersion_heater"}
SCREENS = {"TV’s less than 21 inch": "tv_small", "TV’s greater than 21 inch": "tv_large", "Desk-top computers": "desktop_pc",
           "Lap-top computers": "laptop", "Games consoles, such as xbox, playstation or Wii": "games_console"}


class Survey:
    """The pre-trial survey, with columns found by question number and item text."""

    def __init__(self, path=SURVEY):
        raw = Path(path).read_bytes()
        text = raw.decode("utf-8-sig") if raw.startswith(b"\xef\xbb\xbf") else raw.decode("cp1252")
        rows = list(csv.reader(io.StringIO(text)))
        self.header = [h.strip() for h in rows[0]]
        self.rows = [[v.strip() for v in r] for r in rows[1:]]

    def column(self, question, item=None):
        # "Question 470: Which ... heat your: Gas" -> item "Gas"; "Question 49004: Washing machine  INT:PROBE" -> "Washing machine ..."
        norm = lambda text: " ".join(text.split())  # noqa: E731
        hits = [i for i, h in enumerate(self.header)
                if h.split(":")[0] == f"Question {question}" and (item is None or norm(h.split(": ")[-1]).startswith(norm(item)))]
        if len(hits) != 1:
            raise KeyError(f"Question {question} {item!r}: {len(hits)} columns")
        return hits[0]


def _count(code):
    return max(0, int(code) - 1) if code and code.isdigit() else None


def _year_built(answer, age_class):
    if answer and answer.isdigit() and 1600 <= int(answer) <= 2010:
        return int(answer)
    return 2009 - HOME_AGE_YEARS[age_class] if age_class in HOME_AGE_YEARS else None


def _floor_area(value, unit):
    if not value or not value.replace(".", "").isdigit() or float(value) >= 999999:
        return None
    area = float(value) * (0.092903 if unit == "2" else 1.0)
    return round(area, 1) if 15 <= area <= 1000 else None       # outside that range the answer is not a floor area


def households(survey=None):
    s = survey or Survey()
    allocation = {}
    with open(ALLOCATION, encoding="utf-8-sig") as handle:
        for r in csv.DictReader(handle):
            allocation[r["ID"].strip()] = (r["Code"].strip(), r["Residential - Tariff allocation"].strip().upper(),
                                           r["Residential - stimulus allocation"].strip().upper())
    c = {k: s.column(*k) for k in [("300",), ("310",), ("401",), ("405",), ("406",), ("410",), ("420",), ("430",),
                                   ("43111",), ("4312",), ("450",), ("452",), ("453",), ("4531",), ("6103",),
                                   ("61031",), ("460",), ("47001",), ("47011",), ("4801",), ("4704",), ("471",),
                                   ("473",), ("4905",), ("4906",), ("4907",), ("4908",), ("4909",), ("4900009",)]}
    space_cols = {key: s.column("470", item) for item, key in SPACE.items()}
    water_cols = {key: s.column("4701", item) for item, key in WATER.items()}
    device_cols = {key: s.column("49002", item) for item, key in DEVICE_ITEMS.items()}
    cooker_col = s.column("49002", "Electric cooker")
    screen_cols = {key: s.column("490002", item) for item, key in SCREENS.items()}
    use_cols = {"washing_machine": s.column("49004", "Washing machine"), "tumble_dryer": s.column("49004", "Tumble dryer"),
                "dishwasher": s.column("49004", "Dishwasher")}
    minute_cols = {"electric_shower": s.column("490004"), "pumped_shower": s.column("4900004"),
                   "electric_cooker": s.column("4900005"), "plugin_heater": s.column("4900006"),
                   "water_pump": s.column("4900007"), "immersion_heater": s.column("4900008")}
    screen_use = {key: s.column("49022", item) for item, key in SCREENS.items()}
    frugal = s.column("4332", "I/we have already done a lot")

    out = []
    for r in s.rows:
        sid = r[0]
        code, tariff, stimulus = allocation.get(sid, ("", "", ""))
        if code != "1":
            continue
        g = lambda key: r[c[key]]  # noqa: E731
        living = g(("410",))
        if living == "1":
            adults, children = 1, 0
        else:
            adults = int(g(("420",))) if g(("420",)).isdigit() else None
            children = int(g(("43111",))) if living == "3" and g(("43111",)).isdigit() else 0
        if adults is None or adults >= 7 or children >= 7:
            continue                                     # "7 or more": exact size unknown
        members = [Member(id=f"A{i + 1}", group="adult") for i in range(adults)] + \
                  [Member(id=f"C{i + 1}", group="child") for i in range(children)]
        members[0].age_band = AGE_BANDS.get(g(("300",)))
        members[0].note = "survey respondent"
        facts = [f"{adults} {'adult' if adults == 1 else 'adults'} (15 or older) and {children} "
                 f"{'child' if children == 1 else 'children'} under 15 live here" if living != "1" else "lives alone"]
        if g(("300",)) in AGE_BANDS:
            facts.append(f"the survey respondent is aged {AGE_BANDS[g(('300',))]}")
        if g(("310",)) in EMPLOYMENT_TEXT:
            facts.append(f"the chief income earner is {EMPLOYMENT_TEXT[g(('310',))]}")
        if g(("401",)) in SOCIAL_CLASS:
            facts.append(f"social class of the chief income earner: {SOCIAL_CLASS[g(('401',))]}")
        day_adults = g(("430",)) if living != "1" else None
        if day_adults and day_adults.isdigit():
            n = 0 if day_adults == "8" else int(day_adults)
            facts.append(f"{n} of the adults are typically at home for 5-6 hours during the day")
        if living == "3" and g(("4312",)).isdigit():
            n = 0 if g(("4312",)) == "8" else int(g(("4312",)))
            facts.append(f"{n} of the children are typically at home for 5-6 hours during the day")

        year = _year_built(g(("453",)), g(("4531",)))
        dwelling = Dwelling(type=HOME_TYPE.get(g(("450",))), floor_area_m2=_floor_area(g(("6103",)), g(("61031",))),
                            bedrooms=int(g(("460",))) if g(("460",)) in "12345" and g(("460",)) else None,
                            year_built=year)
        if dwelling.type:
            facts.append(f"home: {dwelling.type.replace('_', '-')}" + (f", built about {year}" if year else "")
                         + (f", {dwelling.bedrooms}{'+' if dwelling.bedrooms == 5 else ''} bedrooms" if dwelling.bedrooms else "")
                         + (f", about {dwelling.floor_area_m2:.0f} m2" if dwelling.floor_area_m2 else ""))
        tenure = {"1": "rented from a private landlord", "2": "rented from the local authority", "3": "owned outright",
                  "4": "owned with a mortgage"}.get(g(("452",)))
        if tenure:
            facts.append(f"the home is {tenure}")

        space = [k for k, i in space_cols.items() if r[i] == "1"]
        water = [k for k, i in water_cols.items() if r[i] == "1"]
        cooking = [COOKING[g(("4704",))]] if g(("4704",)) in COOKING else []
        systems = Systems(space_heating=space, water_heating=water, cooking=cooking)
        if space:
            facts.append("space heating: " + ", ".join(x.replace("_", " ") for x in space))
        if g(("47001",)) in ("1", "2"):
            facts.append(f"the heating {'has' if g(('47001',)) == '1' else 'has no'} timer")
        if water:
            facts.append("water heating: " + ", ".join(x.replace("_", " ") for x in water))
        if g(("47011",)) in ("1", "2"):
            facts.append(f"the hot water or immersion {'has' if g(('47011',)) == '1' else 'has no'} timer")
        if g(("4801",)) in ("1", "2"):
            facts.append(f"the immersion {'is' if g(('4801',)) == '1' else 'is not'} used when the heating is off")
        if cooking:
            facts.append(f"cooking mainly with: {cooking[0].replace('_', ' ')}")
        if g(("471",)) == "2":
            facts.append("the home is not kept adequately warm")
        if g(("473",)) == "1":
            facts.append("went without heating in the last 12 months through lack of money")

        devices = {k: _count(r[i]) for k, i in device_cols.items() if _count(r[i]) is not None}
        cookers = _count(r[cooker_col])
        if cookers is not None:
            devices["electric_hob"] = devices["electric_oven"] = min(cookers, 1)
        tvs = [_count(r[screen_cols[k]]) for k in ("tv_small", "tv_large")]
        if None not in tvs:
            devices["tv"] = sum(tvs)
            facts.append(f"TVs: {tvs[0]} under 21 inch, {tvs[1]} over 21 inch")
        for k in ("desktop_pc", "laptop", "games_console"):
            if _count(r[screen_cols[k]]) is not None:
                devices[k] = _count(r[screen_cols[k]])
        if g(("405",)) in ("1", "2"):
            broadband = g(("405",)) == "1" and g(("406",)) == "1"
            devices["router"] = int(broadband)
            facts.append("broadband internet at home" if broadband else
                         ("internet at home, not broadband" if g(("405",)) == "1" else "no internet at home"))
        owned = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in devices.items() if n and k != "router")
        facts.append(f"appliances recorded: {owned or 'none of those asked about'}")

        for k, i in use_cols.items():
            if devices.get(k) and r[i] in LOADS_PER_DAY:
                facts.append(f"{k.replace('_', ' ')}: {LOADS_PER_DAY[r[i]]} typically (whole household)")
        for k, i in minute_cols.items():
            table = SHOWER_MINUTES if k.endswith("shower") else USE_TIME
            if r[i] in table:
                facts.append(f"{k.replace('_', ' ')} use on a typical day: {table[r[i]]} (whole household)")
        for k, i in screen_use.items():
            if r[i] in SCREEN_HOURS:
                facts.append(f"{k.replace('_', ' ').replace('tv small', 'TVs under 21 inch').replace('tv large', 'TVs over 21 inch')}"
                             f" use: {SCREEN_HOURS[r[i]]} (whole household)")
        if devices.get("freezer_upright") and g(("4900009",)) in ("1", "2"):
            facts.append("the stand-alone freezer runs " + ("all year" if g(("4900009",)) == "2" else "part of the year"))
        if g(("4905",)) in SHARE:
            facts.append(f"energy-saving (CFL) light bulbs: {SHARE[g(('4905',))]} of the bulbs")
        if g(("4906",)) in SHARE:
            facts.append(f"double-glazed windows: {SHARE[g(('4906',))]}")
        insulation = {"1": "attic insulated within the last 5 years", "2": "attic insulated more than 5 years ago",
                      "3": "attic not insulated"}.get(g(("4908",)))
        if insulation:
            facts.append(insulation)
        if g(("4909",)) in ("1", "2"):
            facts.append(f"external walls {'are' if g(('4909',)) == '1' else 'are not'} insulated")
        if g(("4907",)) in ("1", "2") and any(w in water for w in ("electric_immersion", "boiler", "gas", "oil")):
            facts.append(f"the hot-water tank {'has' if g(('4907',)) == '1' else 'has no'} lagging jacket")
        if r[frugal] in ("1", "2"):
            facts.append("agrees: 'we have already done a lot to reduce the amount of electricity we use'")

        cfl = {"1": 0.0, "2": 0.25, "3": 0.5, "4": 0.75, "5": 1.0}.get(g(("4905",)))
        lamp_mix = None if cfl is None else {"cfl": cfl, "incandescent": round(1 - cfl, 2)}   # 2009: the rest incandescent (ASSUMPTION)
        out.append(Household(
            id=f"cer:{sid}", dataset="cer", source_id=sid, country="Ireland", timezone="Europe/Dublin",
            latitude=DUBLIN[0], longitude=DUBLIN[1], device_region="UK", n_people=adults + children,
            members=members, dwelling=dwelling, systems=systems, devices=devices, facts=facts,
            meta={"tariff_group": tariff, "stimulus_group": stimulus, "control": tariff == "E",
                  "benchmark_end": BENCHMARK_END.isoformat(),
                  "employment_chief_earner": EMPLOYMENT.get(g(("310",))),
                  "day_adults": None if not (day_adults and day_adults.isdigit()) else (0 if day_adults == "8" else int(day_adults)),
                  "lamp_mix": lamp_mix, "tank_jacket": g(("4907",)) != "2",
                  # survey usage answer codes (questionnaire classes), for the survey-rules baseline
                  "usage": {"loads_per_day": {k: r[i] for k, i in use_cols.items() if r[i]},
                            "minutes_per_day": {k: r[i] for k, i in minute_cols.items() if r[i]},
                            "screen_hours": {k: r[i] for k, i in screen_use.items() if r[i]},
                            "immersion_timer": g(("47011",)) == "1"},
                  "fabric": fabric_class(g(("4909",)), g(("4908",)), g(("4906",)), year)}))
    return out


def fabric_class(walls, attic, glazing, year):
    """ASSUMPTION (a rule, not fitted): good / average / poor from the survey's insulation, glazing and age answers."""
    score = (walls == "1") + (attic in ("1", "2")) + (glazing in ("4", "5"))
    if year:
        score += 2 if year >= 2000 else 1 if year >= 1980 else -1 if year < 1950 else 0
    return "good" if score >= 4 else "poor" if score <= 1 else "average"


def hourly(meter_ids, files=None):
    """Hourly kWh for the given meters from the six archives."""
    keep = pa.array(sorted(int(m) for m in meter_ids), pa.int32())
    drop_days = np.array([(d - EPOCH).days + 1 for d in CLOCK_CHANGE_DAYS])
    parts = []
    for path in files or sorted(RAW.glob("File*.txt.zip")):
        with zipfile.ZipFile(path) as z:
            data = z.read(z.namelist()[0])
        table = pacsv.read_csv(pa.BufferReader(data), read_options=pacsv.ReadOptions(column_names=["meter", "code", "kwh"]),
                               parse_options=pacsv.ParseOptions(delimiter=" "),
                               convert_options=pacsv.ConvertOptions(column_types={"meter": pa.int32(), "code": pa.int32(),
                                                                                   "kwh": pa.float32()}))
        table = table.filter(pa.compute.is_in(table["meter"], value_set=keep))
        df = table.to_pandas()
        day, slot = df["code"].to_numpy() // 100, df["code"].to_numpy() % 100
        ok = (slot >= 1) & (slot <= 48) & ~np.isin(day, drop_days)
        df = pd.DataFrame({"meter": df["meter"].to_numpy()[ok], "day": day[ok].astype(np.int16),
                           "hour": ((slot[ok] - 1) // 2).astype(np.int8), "kwh": df["kwh"].to_numpy()[ok]})
        parts.append(df.groupby(["meter", "day", "hour"], sort=False)["kwh"].agg(["sum", "count"]))
        print(json.dumps({"file": path.name, "rows_kept": int(ok.sum())}), flush=True)
    agg = pd.concat(parts).groupby(level=[0, 1, 2]).sum()
    agg = agg[agg["count"] == 2].reset_index()            # both half-hours present (a duplicate would give 3+)
    dates = pd.to_datetime(EPOCH) + pd.to_timedelta(agg["day"].astype(int) - 1, unit="D")
    return pd.DataFrame({"home": "cer:" + agg["meter"].astype(str), "date": dates.dt.date,
                         "hour": agg["hour"].astype(np.int8), "kwh": (agg["sum"] * VALUE_TO_KWH).astype(np.float32)})


def main():
    hh = households()
    write_households(hh, OUT / "households.jsonl")
    print(json.dumps({"households": len(hh), "control": sum(h.meta["control"] for h in hh)}))
    table = hourly([h.source_id for h in hh])
    table.to_parquet(OUT / "hourly.parquet", index=False)
    summary = {"households": len(hh), "homes_with_readings": int(table["home"].nunique()), "hours": len(table),
               "first_date": str(table["date"].min()), "last_date": str(table["date"].max()),
               "dropped_days": [d.isoformat() for d in CLOCK_CHANGE_DAYS], "benchmark_end": BENCHMARK_END.isoformat()}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
