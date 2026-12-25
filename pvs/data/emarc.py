"""eMARC (Prayas Energy Group), India 2018-20 (Harvard Dataverse doi:10.7910/DVN/YJ5SP1 and doi:10.7910/DVN/HUMNAQ, CC0).

Inputs (data/raw/emarc/): household survey summary (one row per home: region, rooms, people, floor area, appliance
counts), deployment table (which meter is the home's main line) and the 15-minute load blocks (average kW).

Outputs (data/processed/emarc/): households.jsonl; hourly.parquet with hourly kWh = mean of the hour's four 15-minute
loads, kept only when all four are present. Days on which every block of a home is exactly 0 kW are dropped (meter not
reporting). Block 0 is 00:00-00:15 Indian Standard Time (checked: the mean load peaks at 06:00-08:00 and 19:00-21:00).
Dates from 2020-03-22 (first COVID-19 curfew) are kept here; the evaluation protocol decides whether to use them.

The survey's "Water heaters" count covers every electric water heater (storage geysers and instant ones; in Indian
usage both are "geysers"), so it is recorded on the geyser key and, when it is 0, the instant water heater and the
electric shower are recorded as 0 as well (as RECON-SL does for the water heaters its survey covers).

    python -m pvs.data.emarc
"""
import json

import numpy as np
import pandas as pd

from pvs import paths
from pvs.data.schema import Dwelling, Household, Member, Systems, write_households

RAW = paths.RAW / "emarc"
OUT = paths.PROCESSED / "emarc"
# region -> (state, area type, latitude, longitude); coordinates of the city or district centre (ASSUMPTION)
REGIONS = {"Pune city": ("Maharashtra", "urban", 18.52, 73.86), "Pune": ("Maharashtra", "semi-urban", 18.52, 73.86),
           "Aurangabad": ("Maharashtra", "semi-urban", 19.88, 75.34), "Kanpur rural": ("Uttar Pradesh", "rural", 26.45, 80.33),
           "Gonda": ("Uttar Pradesh", "rural", 27.13, 81.96)}
DEVICES = {"Inverter": "inverter_ups", "Ceiling Fans": "ceiling_fan", "Air Coolers": "air_cooler",
           "Air-Conditioners": "air_conditioner", "Fridge": "fridge", "TV": "tv", "Water heaters": "geyser",
           "Washing Machine": "washing_machine", "Mixer": "mixer_grinder", "Iron": "iron", "Micro-wave": "microwave"}


def households():
    s = pd.read_excel(RAW / "eMARC_household_survey_summary.xlsx")
    dep = pd.read_excel(RAW / "Household-Deployment_basic_info.xlsx")
    types = dep.drop_duplicates("household_id").set_index("household_id")["Household type"].to_dict()
    out = []
    for _, r in s.iterrows():
        hid = str(r["HHID"]).strip()
        state, area_type, lat, lon = REGIONS[r["Region"]]
        people = int(r["No. of People"])
        devices = {key: int(r[col]) for col, key in DEVICES.items() if pd.notna(r[col])}
        if devices.get("geyser") == 0:                       # "Water heaters" covers every electric water heater
            devices.update(instant_water_heater=0, electric_shower=0)
        rooms = int(r["Rooms"]) if pd.notna(r["Rooms"]) and r["Rooms"] > 0 else None
        area = round(float(r["Area in Sqft"]) * 0.092903, 1) if pd.notna(r["Area in Sqft"]) else None
        lights = int(r["Lights"]) if pd.notna(r["Lights"]) and r["Lights"] > 0 else None
        facts = [f"{people} people live here (the survey records only the number of people)",
                 f"place: {r['Region']}, {state}, India ({area_type})"]
        if rooms:
            facts.append(f"{rooms} rooms")
        if area:
            facts.append(f"floor area about {area:.0f} m2 ({int(r['Area in Sqft'])} sq ft)")
        if lights:
            facts.append(f"{lights} light points")
        owned = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in devices.items() if n)
        facts.append(f"appliances recorded: {owned or 'none'}")
        facts.append("the survey did not ask about kettles, electric cooking, dishwashers, tumble dryers, computers or space heating")
        out.append(Household(
            id=f"emarc:{hid}", dataset="emarc", source_id=hid, country="India", region=r["Region"],
            timezone="Asia/Kolkata", latitude=lat, longitude=lon, device_region="IN", n_people=people,
            members=[Member(id=f"P{i + 1}") for i in range(people)],
            dwelling=Dwelling(rooms=rooms, floor_area_m2=area),
            systems=Systems(space_heating=["none"], water_heating=["electric_geyser"] if devices.get("geyser") else []),
            devices=devices, light_points=lights, facts=facts,
            meta={"state": state, "area_type": area_type, "household_type": types.get(hid)}))
    return out


def hourly(households):
    dep = pd.read_excel(RAW / "Household-Deployment_basic_info.xlsx")
    main = dep[dep["Deployment type"].str.lower() == "mainline"]
    home_of = dict(zip(main["deployment_id"], "emarc:" + main["household_id"].astype(str)))
    wanted = {h.id for h in households}
    lb = pd.read_csv(RAW / "eMARC_load_blocks.csv")
    lb = lb[lb["deployment_id"].isin(home_of)]
    lb["home"] = lb["deployment_id"].map(home_of)
    lb = lb[lb["home"].isin(wanted)]
    if lb.duplicated(["home", "date", "block"]).any():
        raise ValueError("a home has two main-line readings for the same block")
    lb["date"] = pd.to_datetime(lb["date"], format="%m/%d/%Y").dt.date
    zero_day = lb.groupby(["home", "date"])["Load (kW)"].transform(lambda x: (x == 0).all())
    lb = lb[~zero_day]
    lb["hour"] = (lb["block"] // 4).astype(np.int8)
    agg = lb.groupby(["home", "date", "hour"])["Load (kW)"].agg(["mean", "count"]).reset_index()
    agg = agg[agg["count"] == 4]
    return pd.DataFrame({"home": agg["home"], "date": agg["date"], "hour": agg["hour"],
                         "kwh": agg["mean"].astype(np.float32)}), int(zero_day.sum())


def main():
    hh = households()
    write_households(hh, OUT / "households.jsonl")
    table, zero_rows = hourly(hh)
    table.to_parquet(OUT / "hourly.parquet", index=False)
    summary = {"households": len(hh), "homes_with_readings": int(table["home"].nunique()), "hours": len(table),
               "first_date": str(table["date"].min()), "last_date": str(table["date"].max()),
               "blocks_dropped_on_all_zero_days": zero_rows}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
