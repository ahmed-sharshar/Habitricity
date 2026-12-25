"""RECON-SL, Sri Lanka 2023-24 (IEEE DataPort doi:10.21227/n1dk-q860, CC BY 4.0; LIRNEasia / Lanka Electricity Company).

Inputs (data/raw/reconsl/extracted/data/): wave-1 survey tables (household, members, appliances with hours of use last
week, room, light, fan and AC rosters, water heating and cooking, solar generation), wave-2 behaviour answers, and the
15-minute smart-meter readings (cumulative import register, kWh, local time).

Outputs (data/processed/reconsl/):
- households.jsonl: wave-1 households with a smart meter;
- hourly.parquet: kWh of each local clock hour = import register at the next full hour minus the register at this full
  hour, kept only when both readings exist, are one hour apart and give 0-15 kWh.

meta.exclude names homes whose meter import is not the household's consumption or that run large non-household loads:
rooftop solar, an electric vehicle, a hot tub, or a business carried out at home. The evaluation leaves them out.
Floor areas are in square feet in the source (single-storey houses: median 900).

    python -m pvs.data.reconsl
"""
import json

import numpy as np
import pandas as pd
import pyarrow.csv as pacsv

from pvs import paths
from pvs.data.schema import Dwelling, Household, Member, Systems, write_households

RAW = paths.RAW / "reconsl" / "extracted" / "data"
SURVEY = RAW / "survey_data"
OUT = paths.PROCESSED / "reconsl"
# utility area -> weather location (ERA5 point; ASSUMPTION: the area's nearest of four coastal points)
AREA_LOCATION = {**{a: "colombo_north" for a in ("NEGOMBO", "SEEDUWA", "JA-ELA", "KANDANA", "WATTALA", "MAHARA", "DALUGAMA",
                                                 "KOTIKAWATTA", "KOLONNAWA")},
                 **{a: "colombo" for a in ("PITA-KOTTE", "NUGEGODA", "MAHARAGAMA", "BORALASGAMUWA", "KESELWATTA",
                                           "MORATUWA NORTH", "MORATUWA SOUTH", "PANADURA")},
                 **{a: "kalutara" for a in ("KALUTARA", "PAYAGALA", "ALUTHGAMA")},
                 **{a: "galle" for a in ("GALLE", "HIKKADUWA", "AMBALANGODA")}}
COORDS = {"colombo_north": (7.07, 79.89), "colombo": (6.85, 79.90), "kalutara": (6.58, 79.96), "galle": (6.10, 80.15)}
APPLIANCES = {
    "Refrigerator": "fridge", "Separate Freezer": "freezer_upright", "Electric Iron including electric steam iron": "iron",
    "TV": "tv", "Rice cooker": "rice_cooker", "Electric Blender": "mixer_grinder", "Electric grinder": "mixer_grinder",
    "Electric mixer / beater": "mixer_grinder", "Washing Machine": "washing_machine", "Laptops": "laptop",
    "Computers": "desktop_pc", "Dialog TV / Peo TV / Satellite TV box": "set_top_box", "Electric Kettle": "kettle",
    "Toaster / Sandwich toaster": "toaster", "Radio": "hifi", "Sound systems (Subwoofer)/Stereo": "hifi",
    "Home theater system": "hifi", "Routers": "router", "Electric Oven": "electric_oven", "Microwave": "microwave",
    "CCTV camera systems": "cctv", "Electric Water pump": "water_pump",
    "Geyser / Hot water systems for bathrooms which operate from electricity": "geyser",
    "Electric water heater to heat water for drinking purposes": "drinking_water_heater", "Hair dryer": "hair_dryer",
    "DVD / VCD": "dvd_player", "Electric Vacuum Cleaner": "vacuum",
    "Electric cook tops (induction cookers, Infra-red cookers, hot plates)": "induction_cooker",
    "Oxygen filter for fish tank": "aquarium_pump", "Printer": "printer", "Air fryer": "air_fryer",
    "Clothes dryer": "tumble_dryer", "Dish washer": "dishwasher", "Gaming console/PlayStation": "games_console",
    "Electric Sewing machine": "sewing_machine", "Mobile phone - Smart phones": "phone_charger",
    "Mobile phone - Basic phones": "phone_charger", "Mobile phone - Feature phones": "phone_charger",
    "Electric heater (to control room temperature)": "plugin_heater"}
# device kinds the appliance list already asks about under another name: not listed means not owned
COVERED = {"electric_hob",                                   # "Electric cook tops (... hot plates)"
           "fridge_freezer", "freezer_chest",                # "Refrigerator", "Separate Freezer"
           "electric_shower", "instant_water_heater", "immersion_heater",   # "Geyser / Hot water systems ..."
           "storage_heater"}                                 # "Electric heater (to control room temperature)"
FANS = {"Ceiling fan": "ceiling_fan", "Exhaust fan": "exhaust_fan"}          # every other fan type -> pedestal_fan
LAMPS = {"LED": "led", "Tube Light (LED)": "led", "CFL": "cfl", "Incandescent": "incandescent", "Halogen": "halogen",
         "Flood light": "halogen", "Tube Light (conventional)": "tube"}       # Other, Flashlight -> led
WATER = {"We have an in-built water heating system powered solely by the grid supply.": ["electric_geyser"],
         "We have an in-built water heating system powered solely by solar energy.": ["solar"],
         "We have an in-built water heating system powered both by solar and the grid supply.": ["solar", "electric_geyser"],
         "We don't have an inbuilt system for water heating, we use heated water through an electric kettle/heater.": ["electric_kettle"],
         "None, we do not use hot water for bathing or body wash purposes.": ["none"]}
COOKING = {"gas_used_for_cooking": "lpg", "electricity_from_national_grid_used_for_cooking": "electric",
           "firewood_used_for_cooking": "biomass", "kerosene_used_for_cooking": "kerosene",
           "coconut_shells_or_charcoal_used_for_cooking": "biomass", "sawdust_or_paddy_husk_used_for_cooking": "biomass",
           "biogas_used_for_cooking": "other"}


def _work(activity):
    a = str(activity).lower()
    for key, value in (("student", "student"), ("household activities", "home"), ("seeking", "unemployed"),
                       ("too old", "not_working"), ("retired", "retired"), ("pension", "retired"),
                       ("economic activity", "employed")):
        if key in a:
            return value
    return None


def households():
    hi = pd.read_csv(SURVEY / "wave_1" / "w1_household_information_and_history.csv")
    de = pd.read_csv(SURVEY / "wave_1" / "w1_demographics.csv")
    app = pd.read_csv(SURVEY / "wave_1" / "w1_appliances.csv")
    eg = pd.read_csv(SURVEY / "wave_1" / "w1_electricity_generation_water_heating_cooking.csv")
    fans = pd.read_csv(SURVEY / "wave_1" / "w1_fan_roster.csv")
    lights = pd.read_csv(SURVEY / "wave_1" / "w1_light_roster.csv")
    acs = pd.read_csv(SURVEY / "wave_1" / "w1_ac_roster.csv")
    rooms = pd.read_csv(SURVEY / "wave_1" / "w1_room_roster.csv")
    behaviour = pd.read_csv(SURVEY / "wave_2" / "w2_behaviour.csv").drop_duplicates("household_ID").set_index("household_ID")
    eg = eg.set_index("household_ID")
    out = []
    for _, r in hi[hi["type_of_electricity_meter"] == "Smart meter"].iterrows():
        hid = r["household_ID"]
        people = de[de["household_ID"] == hid]
        a = app[app["household_ID"] == hid]
        f = fans[fans["household_ID"] == hid]
        li = lights[lights["household_ID"] == hid]
        ac = acs[acs["household_ID"] == hid]
        rm = rooms[rooms["household_ID"] == hid]
        g = eg.loc[hid] if hid in eg.index else None
        location = AREA_LOCATION.get(str(r["electricity_provider_csc_area"]).strip(), "colombo")
        members, facts = [], []
        adults = children = 0
        for _, p in people.iterrows():
            age = p["age"] if pd.notna(p["age"]) else None
            child = age is not None and age < 15
            children, adults = children + child, adults + (not child)
            mid = f"{'C' if child else 'A'}{children if child else adults}"
            work = _work(p["main_activity_engaged_in"])
            members.append(Member(id=mid, group="child" if child else "adult", age_band=None if age is None else str(int(age)),
                                  work_status=work, note=str(p["relationship_to_the_head_of_household"])))
            text = f"{mid}: {int(age) if age is not None else 'age not recorded'}, {str(p['gender']).lower()}, " \
                   f"{str(p['relationship_to_the_head_of_household']).lower()}"
            if pd.notna(p["main_activity_engaged_in"]):
                text += f"; main activity: {str(p['main_activity_engaged_in'])[:90].lower()}"
            if pd.notna(p["main_occupation"]):
                text += f"; occupation: {str(p['main_occupation']).lower()}"
            if pd.notna(p["no_of_hours_stayed_at_home_during_last_week"]):
                text += f"; at home about {p['no_of_hours_stayed_at_home_during_last_week']:.0f} of 168 hours last week"
            if pd.notna(p["member_went_out_for_work_or_not_during_last_week"]):
                text += f"; went out for work last week: {str(p['member_went_out_for_work_or_not_during_last_week']).lower()}"
            facts.append(text)
        if not members:
            continue
        devices = {}
        for t, key in APPLIANCES.items():
            n = int((a["appliance_type"] == t).sum())
            if n:
                devices[key] = devices.get(key, 0) + n
        for key in set(APPLIANCES.values()) | COVERED:
            devices.setdefault(key, 0)                          # the survey lists every appliance owned
        devices["ceiling_fan"] = int((f["type_of_the_fan"] == "Ceiling fan").sum())
        devices["exhaust_fan"] = int((f["type_of_the_fan"] == "Exhaust fan").sum())
        devices["pedestal_fan"] = int((~f["type_of_the_fan"].isin(FANS)).sum())
        devices["air_conditioner"] = len(ac)
        usage = a.groupby("appliance_type")["no_of_hours_used_during_last_week"].sum(min_count=1)   # NaN: not asked
        hours_by_key = {}
        for t, h in usage.items():
            if t in APPLIANCES and pd.notna(h):                 # several survey items share a device key: add them
                hours_by_key[APPLIANCES[t]] = hours_by_key.get(APPLIANCES[t], 0.0) + float(h)
        for t, hours in usage.items():
            if t in APPLIANCES and hours > 0:
                facts.append(f"{t}: used about {hours:.1f} hours in total last week" if hours < 10 else f"{t}: used about {hours:.0f} hours in total last week")
        others = sorted(set(a["appliance_type"]) - set(APPLIANCES) - {"TV antenna", "Fixed phones"})
        if others:
            facts.append("also owns (not simulated): " + ", ".join(o.lower() for o in others))
        for name, sub in (("ceiling fans", f[f["type_of_the_fan"] == "Ceiling fan"]), ("other fans", f[f["type_of_the_fan"] != "Ceiling fan"])):
            if len(sub):
                facts.append(f"{len(sub)} {name}: on about {sub['no_of_hours_fan_was_on_during_daytime_last_week'].sum():.0f} hours by day "
                             f"and {sub['no_of_hours_fan_was_on_during_night_last_week'].sum():.0f} hours at night in total last week")
        power = {}
        if len(ac):
            facts.append(f"{len(ac)} air conditioner(s): on about {ac['no_of_hours_ac_was_on_during_daytime_last_week'].sum():.0f} hours "
                         f"by day and {ac['no_of_hours_ac_was_on_during_night_last_week'].sum():.0f} hours at night in total last week")
            watts = ac["wattage_of_the_ac"].where(ac["wattage_of_the_ac"] > 0).dropna()
            if len(watts):
                power["air_conditioner"] = float(watts.mean())
        lamp_mix = lamp_w = None
        if len(li):
            kinds = li["type_of_the_bulb"].map(LAMPS).fillna("led")
            lamp_mix = (kinds.value_counts(normalize=True).round(3)).to_dict()
            watts = li["wattage_of_the_bulb"].where(li["wattage_of_the_bulb"] > 0).dropna()
            lamp_w = float(watts.mean()) if len(watts) else None
            facts.append(f"{len(li)} light bulbs ({', '.join(f'{v:.0%} {k}' for k, v in lamp_mix.items())}); on about "
                         f"{li['no_of_hours_bulb_was_on_during_daytime_last_week'].sum():.0f} bulb-hours by day and "
                         f"{li['no_of_hours_bulb_was_on_during_night_last_week'].sum():.0f} bulb-hours at night last week")
        water = WATER.get(g["water_heating_method_for_bathing"], ["other"]) if g is not None else []
        cooking = [v for k, v in COOKING.items() if g is not None and str(g.get(k)) == "Yes"]
        if g is not None:
            facts.append(f"water heating for bathing: {str(g['water_heating_method_for_bathing']).lower()}")
            if pd.notna(g.get("household_members_used_hot_water_last_week")):
                facts.append(f"hot water used by members last week: {str(g['household_members_used_hot_water_last_week']).lower()}")
            if pd.notna(g.get("no_of_times_food_cooked_last_week")):
                facts.append(f"food cooked {g['no_of_times_food_cooked_last_week']} last week")
            if cooking:
                facts.append("cooking energy: " + ", ".join(sorted(set(cooking))))
            facts.append(f"water supply: {str(g['method_of_receiving_water']).lower()}")
        area = round(float(r["floor_area"]) * 0.092903, 1) if pd.notna(r["floor_area"]) else None
        facts.append(f"home: {str(r['type_of_house']).lower()}, built {str(r['built_year_of_the_house']).lower()}, "
                     f"walls {str(r['main_material_used_for_walls_of_the_house']).lower()}, roof {str(r['main_material_used_for_roof_of_the_house']).lower()}"
                     + (f", about {area:.0f} m2" if area else "") + f", {len(rm)} rooms")
        facts.append(f"{str(r['own_the_house_or_living_on_rent']).lower()}")
        facts.append(f"socio-economic class {r['socio_economic_class']}; monthly household expenditure about "
                     f"{r['total_monthly_expenditure_of_last_month']:.0f} LKR" if pd.notna(r["total_monthly_expenditure_of_last_month"])
                     else f"socio-economic class {r['socio_economic_class']}")
        if hid in behaviour.index:
            b = behaviour.loc[hid]
            for col in ("behaviour_of_ironing_clothes", "behaviour_around_drying_clothes", "behaviour_around_night_lighting"):
                if pd.notna(b[col]):
                    facts.append(f"{col.replace('_', ' ')}: {str(b[col])[3:].strip().lower()}")
        exclude = []
        if g is not None and g["generate_electicity_using_solar_energy"] == "Yes":
            exclude.append("solar")
        if a["appliance_type"].str.startswith("Electric vehicles").any():
            exclude.append("electric vehicle")
        if (a["appliance_type"] == "Hot tub").any():
            exclude.append("hot tub")
        if r["is_there_business_carried_out_in_the_household"] == "Yes":
            exclude.append("business at home")
        lat, lon = COORDS[location]
        out.append(Household(
            id=f"reconsl:{hid}", dataset="reconsl", source_id=hid, country="Sri Lanka",
            region=str(r["electricity_provider_csc_area"]).strip().title(), timezone="Asia/Colombo", latitude=lat,
            longitude=lon, device_region="IN", n_people=len(members), members=members,
            dwelling=Dwelling(type=str(r["type_of_house"]), floor_area_m2=area, rooms=len(rm) or None),
            systems=Systems(space_heating=["none"], water_heating=water, cooking=sorted(set(cooking))),
            devices=devices, light_points=len(li) or None, facts=facts,
            meta={"lamp_mix": lamp_mix, "lamp_w": lamp_w, "power_w": power, "exclude": exclude, "weather": location,
                  # survey usage answers (hours last week), for the survey-rules baseline
                  "usage": {"appliance_hours_week": hours_by_key,
                            "fan_hours_week": {k: [float(sub["no_of_hours_fan_was_on_during_daytime_last_week"].sum()),
                                                   float(sub["no_of_hours_fan_was_on_during_night_last_week"].sum())]
                                               for k, sub in (("ceiling_fan", f[f["type_of_the_fan"] == "Ceiling fan"]),
                                                              ("exhaust_fan", f[f["type_of_the_fan"] == "Exhaust fan"]),
                                                              ("pedestal_fan", f[~f["type_of_the_fan"].isin(FANS)])) if len(sub)},
                            "ac_hours_week": [float(ac["no_of_hours_ac_was_on_during_daytime_last_week"].sum()),
                                              float(ac["no_of_hours_ac_was_on_during_night_last_week"].sum())] if len(ac) else None,
                            "bulb_hours_week": [float(li["no_of_hours_bulb_was_on_during_daytime_last_week"].sum()),
                                                float(li["no_of_hours_bulb_was_on_during_night_last_week"].sum())] if len(li) else None,
                            "member_home_hours": {m.id: float(h) for m, h in zip(members, people["no_of_hours_stayed_at_home_during_last_week"]) if pd.notna(h)}}}))
    return out


def hourly(households):
    wanted = {h.source_id for h in households}
    parts = []
    for path in sorted((RAW / "consumption_data" / "smart_meter" / "15min_interval").glob("smart_15min_*.csv")):
        table = pacsv.read_csv(path, convert_options=pacsv.ConvertOptions(
            include_columns=["household_ID", "date", "time", "importkwh(kwh)"]))
        df = table.to_pandas()
        df = df[df["household_ID"].isin(wanted)]
        df = df[[t.minute == 0 for t in df["time"]]]
        df["stamp"] = pd.to_datetime(df["date"].astype(str) + " " + df["time"].astype(str))
        parts.append(df[["household_ID", "stamp", "importkwh(kwh)"]])
        print(json.dumps({"file": path.name, "full_hour_readings": len(df)}), flush=True)
    df = pd.concat(parts).drop_duplicates(["household_ID", "stamp"]).sort_values(["household_ID", "stamp"])
    nxt = df.groupby("household_ID").shift(-1)
    ok = (nxt["stamp"] - df["stamp"] == pd.Timedelta(hours=1))
    kwh = nxt["importkwh(kwh)"] - df["importkwh(kwh)"]
    ok &= (kwh >= 0) & (kwh <= 15)
    df = df[ok]
    return pd.DataFrame({"home": "reconsl:" + df["household_ID"], "date": df["stamp"].dt.date,
                         "hour": df["stamp"].dt.hour.astype(np.int8), "kwh": kwh[ok].astype(np.float32)})


def main():
    hh = households()
    write_households(hh, OUT / "households.jsonl")
    table = hourly(hh)
    table.to_parquet(OUT / "hourly.parquet", index=False)
    summary = {"households": len(hh), "excluded": sum(bool(h.meta["exclude"]) for h in hh),
               "homes_with_readings": int(table["home"].nunique()), "hours": len(table),
               "first_date": str(table["date"].min()), "last_date": str(table["date"].max())}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
