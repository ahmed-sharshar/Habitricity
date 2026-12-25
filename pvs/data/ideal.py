"""IDEAL Household Energy Dataset, Edinburgh, the Lothians and south Fife, Scotland, August 2016 - June 2018 (University
of Edinburgh, doi:10.7488/ds/2836, CC BY 4.0; cite Goddard et al. 2021 and Pullinger et al. 2021, Scientific Data 8:146).

Inputs (data/raw/ideal/, streamed from the zips, nothing is unpacked):
- metadata_and_surveys.zip: home, person, room, appliance, other_appliance, meterreading; survey_responses;
- household_sensors.zip: the 254 "electric-mains_electric-combined" files (30 A and 100 A clamps merged by the dataset's
  authors; one apparent-power reading a second, W, UTC, no gap filling) and the 32 "electric-subcircuit_mains" files
  (real power every 5 s, enhanced homes; used only to check the clamps).
Not used: the auxiliary hourly means (means of whatever was received, so a half-missed hour looks complete; they equal
the hourly mean of the 1-second file cut to whole W), gas, room, appliance, light and weather sensors.

Outputs (data/processed/ideal/):
- households.jsonl: the homes with mains data (254 of 255; home 223 has none), all surveyed face to face at installation;
- hourly.parquet: home, date, hour (Europe/London clock), kwh;
- minutes/: cache, per file the received seconds and their sum in each UTC minute (delete it to rebuild);
- meter_check.csv: per home the mains against real power and against the billing meter (never used to change a target);
- summary.json.

Electricity
- Unit: W of apparent power, so an hour's kWh is the mean over its minutes / 1000. It is NOT real energy. Reactive small
  loads read high (real power under 200 W: ratio 1.24), large loads read low (above 2 kW: 0.90); the totals nearly
  cancel (medians over homes: 1.01 of real power in 32 enhanced homes, 1.08 of the billing meter in 84). The two
  references disagree and both cover a minority of homes, so nothing is rescaled.
- Fully measured hour: every one of the 60 minutes has at least one reading after runs of at most MAX_GAP_MIN minutes
  without any are interpolated between the neighbouring minutes (lost radio packets; the share is in summary.json). An
  hour with any longer gap is dropped, and its day is then not complete.
- Outliers: the dataset's authors removed one-second spikes and impossible values (auxiliary anomalous readings). No
  further clipping: the largest released second is 47 kW and the highest whole day 54 kWh. No hour reads zero.
- Dropped: the four clock-change days, and 2018-04-17 08:00-10:00 UTC (server fault, "unreliable" in IDEALdata.md).
- Timestamps are UTC in the source and converted to Europe/London.

Solar PV. Microgeneration, storage heaters, heat pumps, electric-vehicle charging, hot water other than from the combi
boiler and prepayment made a home ineligible (Overview, Box 1), so no home should have solar (meta.solar_pv False) and
meta.exclude is never used for it. A home with PV would have to be excluded: a clamp measures apparent power, which has
no sign, so export would look like use. As a check, hourly load at 10:00-16:00 in April-September correlates with
irradiance at r between -0.33 and 0.22 in the 245 homes with 100 such hours (median -0.03): no clear solar home.

Recorded and not recorded
- Gas combi boiler: from the eligibility rule, not a question. Every home therefore gets space_heating gas_boiler and
  water_heating gas_combi; the same rule gives broadband (router 1). Economy 7, light points, lamp types, insulation and
  how often anything is used are not in the data. Tariffs are not loaded: their two price columns are of mixed units.
- Portable and small devices (other_appliance) come from a questionnaire that says "if none write 0"; every home answered
  it, so a missing row is a recorded 0. "5+" is stored as 5.
- Large appliances (appliance) are a technician's room-by-room inventory listing what is present; it is visibly
  incomplete for some early homes (17 homes, mostly ids 59-80, have no washing machine). ASSUMPTION: absent means a
  recorded 0 only where the same part of the inventory was clearly done: cold, cooking and small kitchen appliances where
  a fridge, a hob and an oven are listed; laundry and dishwasher where a washing machine or washer-dryer is; electric
  shower where a bath or shower is. Elsewhere an unlisted appliance is left out of `devices` (unknown).
- The inventory's `number` is not a plain count (4 for hobs = rings, 2 for ovens = compartments, 2 for 13% of the
  washing machines and 20% of kettles, only in homes installed later). ASSUMPTION: one appliance per (type, room) row;
  for fridges, freezers and fridge-freezers a 2 is kept and a larger number is read as 1. Raw numbers: meta.inventory.
- Rows of class "other" repeat appliances moved to plug monitors in enhanced homes and are skipped.
- Mappings (ASSUMPTION): freezer -> freezer_upright; portable electric fan -> pedestal_fan; portable air conditioner -> air_conditioner; portable electric heater -> plugin_heater. "Stereos,
  radios and other sound systems" mixes kinds, so only a 0 is stored (hifi 0). Sound systems, media boxes, phones, tablets, blankets, dehumidifiers, grills and outdoor equipment have no matching key: facts only.
- Adults are 15 or older (age bands are five years wide), children 0-14. Roster: the people reported at installation, not
  those who joined later. Where residents exceed the people described, the rest are members of unknown age; where
  residents are fewer, the first ones. Four homes with no recorded size have meta.exclude.
- Dwelling: floor area = sum of the measured indoor rooms; rooms = bedrooms, living, dining, study, play rooms and
  kitchen-living rooms; storeys = distinct storeys of those rooms and the kitchen
  (a flat's meter cupboard on the ground floor is not a storey); year_built = the stated year or the middle of
  the era (ERA_YEAR, ASSUMPTION). A "house_or_bungalow" is stored as "house".
- Household composition and answers are those at installation; later surveys give only attitudes to warmth (2018).

Intervention: homes used an energy-feedback app; a randomised trial compared treatment and control groups from 2017
(meta.study_class, meta.cohort). Unlike CER's, the treatment is advice only (no tariff) and dropping it would lose more
than half the homes, so nothing is excluded (ASSUMPTION); the two meta fields allow it.

Region = home.location (Edinburgh, Midlothian, WestLothian, EastLothian, Fife), no finer. Weather: one point per region,
the council-area centroid (approximate), and Kirkcaldy for Fife because recruitment was in south Fife.

    python -m pvs.data.ideal [workers]
"""
import gzip
import io
import json
import re
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor
from datetime import date

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.csv as pacsv

from pvs import paths
from pvs.data import weather as WX
from pvs.data.schema import Dwelling, Household, Member, Systems, write_households

RAW = paths.RAW / "ideal"
OUT = paths.PROCESSED / "ideal"
SURVEYS, SENSORS = RAW / "metadata_and_surveys.zip", RAW / "household_sensors.zip"
ZONE = "Europe/London"
CLOCK_CHANGE_DAYS = (date(2016, 10, 30), date(2017, 3, 26), date(2017, 10, 29), date(2018, 3, 25))
SERVER_FAULT = ("2018-04-17 08:00", "2018-04-17 10:00")      # UTC, end exclusive
MAX_GAP_MIN = 2
REGIONS = {"Edinburgh": "edinburgh", "Midlothian": "midlothian", "WestLothian": "west_lothian",
           "EastLothian": "east_lothian", "Fife": "kirkcaldy"}       # region -> weather location
ERA_YEAR = {"Before 1850": 1830, "1850-1899": 1875, "1900-1918": 1909, "1919-1930": 1925, "1931-1944": 1938,
            "1945-1964": 1955, "1965-1980": 1973, "1981-1990": 1986, "1991-1995": 1993, "1996-2001": 1999}
WORK = {"Paid work": "employee", "Self-employed": "self_employed", "Retired": "retired",
        "Looking after home/family": "carer", "Unemployed (seeking work)": "unemployed",
        "Unemployed (not seeking work)": "unemployed", "A student at school or in further education": "student",
        "A student in University, college, higher education or adult education": "student",
        "Pre-school/ nursery": "preschool", "Voluntary or unpaid work": "volunteer",
        "Permanently sick/disabled": "unable_to_work", "Other": "other"}
COLD = {"fridge": "fridge", "freezer": "freezer_upright", "fridgefreezer": "fridge_freezer"}
KITCHEN = {**COLD, "electrichob": "electric_hob", "electricoven": "electric_oven", "microwave": "microwave",
           "kettle": "kettle", "toaster": "toaster"}
WET = {"washingmachine": "washing_machine", "washingmachinetumbledrier": "washer_dryer", "tumbledrier": "tumble_dryer",
       "dishwasher": "dishwasher"}
OTHER = {"television": "tv", "computer": "desktop_pc", "laptop": "laptop", "iron": "iron",
         "vacuum_cleaner": "vacuum", "electric_heater": "plugin_heater", "electric_fan": "pedestal_fan",
         "air_conditioning": "air_conditioner"}
OTHER_FACTS = {"sound_system": "stereos, radios and other sound systems",
               "media_entertainment": "TV boxes, players or games consoles (satellite, cable, streaming, recorder, DVD, console)",
               "smartphone": "smartphones", "non_smart_phone": "non-smart mobile phones", "tablet": "tablets",
               "electric_blanket": "electric blankets", "dehumidifier": "dehumidifiers", "humidifier": "humidifiers",
               "gas_heater": "portable gas heaters", "outdoor_light": "mains outdoor lights",
               "outdoor_water_feature": "mains garden water features", "outdoor_hot_tub": "outdoor hot tubs",
               "outdoor_electric_space_heater": "outdoor electric heaters", "outdoor_gas_space_heater": "outdoor gas heaters",
               "motor_vehicle": "cars or vans"}
HABITABLE = ("bedroom", "livingroom", "diningroom", "study", "playroom", "kitchenliving")
RATINGS = {"saveenergy_4b_initial": "importance of using as little energy as possible at home",
           "importance_comfort_4b_initial": "importance of keeping comfortable",
           "importance_convenient_4b_initial": "importance of convenience",
           "importance_spend_4b_initial": "importance of being careful with money",
           "importance_clean_4b_initial": "importance of keeping things clean",
           "aware_energyuse_7a_initial": "idea of how much energy the home uses",
           "effectivepractices_7c_initial": "idea of convenient ways to use less energy",
           "limin_littlefreetime_4b_initial": "agrees they have very little free time",
           "comfortable_temp_1e_end": "agrees (2018) the home is easily kept comfortable on cold days",
           "extra_clothes_choice_2g_end": "agrees (2018) they choose to wear extra clothes to keep warm",
           "extra_clothes_need_2g_end": "agrees (2018) they have to wear extra clothes to keep warm",
           "extra_clothes_avoid_2g_end": "agrees (2018) they prefer light clothes at home even in winter"}
CHANGE = {"ttmsoc_activitiesC_2h_initial": "has already changed some behaviour to use less energy",
          "ttmsoc_activitiesD_2h_initial": "plans to change behaviour to use less energy",
          "ttmsoc_activitiesE_2h_initial": "would like to use less energy but does not know how"}
MINUTE = 60


# ---------------------------------------------------------------- households

def _table(name):
    with zipfile.ZipFile(SURVEYS) as z:
        return pd.read_csv(io.BytesIO(z.read(name)), dtype=str, keep_default_na=False, encoding="utf-8-sig")


def _metadata():
    out = {k: _table(f"metadata/{k}.csv") for k in ("home", "person", "room", "appliance", "other_appliance", "meterreading")}
    return {**out, "responses": _table("surveys/survey_responses.csv")}


def _number(text):
    return 5 if text == "5+" else int(text)


def _members(home, people):
    """(members, facts, size): the people reported at installation (see the docstring)."""
    residents = int(home["residents"]) or None                # 0 = missing
    people = people[people["startdate"] == people["startdate"].min()].sort_values("primaryparticipant", ascending=False,
                                                                                  kind="stable")
    if residents:
        people = people.head(residents)
    members, facts, adults, children = [], [], 0, 0
    for p in people.to_dict("records"):
        work = WORK.get(p["workingstatus"].strip())
        band = p["ageband"]
        age = int(re.match(r"\d+", band)[0]) if band else (0 if work == "preschool" else None)
        group = "unknown" if age is None else "child" if age < 15 else "adult"
        if group == "child":
            children += 1
            mid = f"C{children}"
        else:
            adults += 1
            mid = f"A{adults}"
        notes = [n for n, on in (("survey respondent", p["primaryparticipant"] == "1"),
                                 ("highest earner", p["highest_earner"] == "1")) if on]
        members.append(Member(id=mid, group=group, age_band=band or None, work_status=work, note=", ".join(notes) or None))
        relation = p["relationtoprimary"].split(",")[0].lower()
        text = [f"aged {band}" if band else "age not given"]
        if p["workingstatus"].strip():
            text.append(p["workingstatus"].strip().replace("A student", "student").lower())
        if p["weeklyhoursofwork"]:
            text.append(f"{p['weeklyhoursofwork']} hours of paid work a week")
        if p["education"].strip() and group == "adult" and work != "student":
            text.append("education: " + p["education"].split(", e.g.")[0].split(" (or")[0].strip())
        facts.append(f"{mid}" + (f" ({relation} of the respondent)" if relation.startswith(("son", "grand", "parent", "brother", "husband"))
                                 else f" ({relation})" if relation else "") + ": " + ", ".join(text)
                     + "".join(f"; {n}" for n in notes))
    missing = (residents or len(members)) - len(members)
    for _ in range(missing):
        adults += 1
        members.append(Member(id=f"A{adults}", group="unknown", note="lives here; not described in the survey"))
    if missing:
        facts.append(f"{missing} more {'person lives' if missing == 1 else 'people live'} here, not described in the survey")
    if residents:
        known = [m for m in members if m.group == "adult"]
        facts.insert(0, "lives alone" if residents == 1 else f"{residents} people live here"
                     + ("" if missing or len(known) + children != residents else
                        f": {len(known)} {'adult' if len(known) == 1 else 'adults'} (15 or older) and {children} "
                        f"{'child' if children == 1 else 'children'} under 15"))
    else:
        facts.insert(0, "the number of people living here was not recorded")
    return members, facts, residents


def _inventory(rows, other):
    """(recorded device counts, hob and oven fuels, facts, raw numbers) of one home."""
    rows = rows[rows["applianceclass"] != "other"]
    present = set(rows["appliancetype"])
    count = {}
    for kind, group in rows.groupby("appliancetype"):
        rooms = group.groupby("roomid")["number"].max().astype(int)
        count[kind] = int((rooms.where(rooms == 2, 1) if kind in COLD else rooms * 0 + 1).sum())
    devices = {}
    done = {"kitchen": bool(present & {"fridge", "fridgefreezer"}) and bool(present & {"gashob", "electrichob"})
            and bool(present & {"gasoven", "electricoven"}),
            "wet": bool(present & {"washingmachine", "washingmachinetumbledrier"}),
            "washing": bool(present & {"bath", "shower", "electricshower"})}
    for part, mapping in (("kitchen", KITCHEN), ("wet", WET), ("washing", {"electricshower": "electric_shower"})):
        for kind, key in mapping.items():
            if kind in count:
                devices[key] = min(count[kind], 1) if key in ("electric_hob", "electric_oven") else count[kind]
            elif done[part]:
                devices[key] = 0
    fuels = [f for f, kinds in (("gas", {"gashob", "gasoven"}), ("electric", {"electrichob", "electricoven"})) if present & kinds]
    facts = []
    for label, gas, electric in (("hob", "gashob", "electrichob"), ("oven", "gasoven", "electricoven")):
        kinds = [k for k, t in (("gas", gas), ("electric", electric)) if t in present]
        if kinds:
            facts.append(f"{label}: {' and '.join(kinds)}")
    if "grill" in present:
        facts.append("electric grill listed")
    washing = [t for t, k in (("bath", "bath"), ("shower fed by the combi boiler", "shower"),
                              ("electric shower", "electricshower")) if k in present]
    if washing:
        facts.append("bathing: " + ", ".join(washing))
    for kind, text in (("gasfire", "fixed gas fire"), ("electricheater", "fixed electric heater"),
                       ("woodburningstove", "wood-burning stove")):
        if kind in present:
            facts.append(f"{text}{'s' if count[kind] > 1 else ''} in {count[kind]} room{'s' if count[kind] > 1 else ''}")
    raw = {k: v for k, v in rows.groupby("appliancetype")["number"].apply(lambda s: [int(x) for x in s]).items() if k != "sink"}
    owned = dict(zip(other["appliance_name"], other["number"]))
    for name, key in OTHER.items():
        devices[key] = _number(owned[name]) if name in owned else 0
    if "sound_system" not in owned:
        devices["hifi"] = 0
    devices["router"] = 1
    for name, text in OTHER_FACTS.items():
        if name in owned:
            facts.append(f"{text}: {owned[name]}")
    if any(n.startswith("other_high_power") for n in owned):
        facts.append("reported other portable high-power appliances (kind not released)")
    return devices, fuels, present, facts, raw


def _rating(text):
    digits = re.findall(r"\d", text)
    return int(digits[0]) if digits else None


def households(metadata=None):
    md = metadata or _metadata()
    with_mains = {re.search(r"home(\d+)_", n)[1] for n in _files("electric-combined")}
    by = {k: dict(list(md[k].groupby("homeid"))) for k in ("person", "room", "appliance", "other_appliance", "responses")}
    out = []
    for home in md["home"].to_dict("records"):
        sid = home["homeid"]
        if sid not in with_mains:
            continue
        region = home["location"]
        lat, lon = WX.LOCATIONS[REGIONS[region]][:2]
        members, facts, residents = _members(home, by["person"][sid])
        devices, fuels, present, kit_facts, raw = _inventory(by["appliance"][sid], by["other_appliance"][sid])

        rooms = by["room"][sid]
        rooms = rooms[rooms["type"] != "outside"]
        area = round(rooms["floorarea"].astype(float).sum() / 10, 1)
        kinds = rooms["type"].value_counts()
        year = int(home["new_build_year"]) if home["new_build_year"] else ERA_YEAR.get(home["build_era"])
        dwelling = Dwelling(type="flat" if home["hometype"] == "flat" else "house", floor_area_m2=area,
                            rooms=int(sum(kinds.get(k, 0) for k in HABITABLE)), bedrooms=int(kinds.get("bedroom", 0)) or None,
                            year_built=year, storeys=int(rooms.loc[rooms["type"].isin((*HABITABLE, "kitchen")), "storey"].nunique()) or None)
        facts.append(f"home: {'flat' if dwelling.type == 'flat' else 'house or bungalow'}, built "
                     + (f"in {home['new_build_year']}" if home["new_build_year"] else home["build_era"])
                     + (f", {dwelling.bedrooms} bedroom{'s' if dwelling.bedrooms > 1 else ''}" if dwelling.bedrooms else "")
                     + f", {area:.0f} m2" + (f" on {dwelling.storeys} storey{'s' if dwelling.storeys > 1 else ''}" if dwelling.storeys else "") + f", entrance on the "
                     f"{home['entry_floor']} floor".replace("Ground", "ground"))
        facts.append("rooms: " + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items())))
        facts.append(f"place: {region}, Scotland ({home['urban_rural_name'].lower()})")
        space = {"Yes - private": "private outdoor space", "Yes - shared with neighbours": "outdoor space shared with neighbours",
                 "No": "no outdoor space"}.get(home["outdoor_space"])
        if space:
            facts.append(space + {"Yes": ", where clothes can be dried", "No": ", not usable to dry clothes"}.get(home["outdoor_drying"], ""))
        drying = rooms[rooms["clothesdrying"].isin(["sometimes", "often"])]
        if len(drying):
            facts.append("clothes are dried indoors in: " + ", ".join(
                f"{t} ({u})" for t, u in drying[["type", "clothesdrying"]].drop_duplicates().itertuples(index=False)))
        facts.append("in a typical week someone is at home for most of the day on "
                     f"{home['occupied_days']} days and for most of the night on {home['occupied_nights']} nights")
        if home["income_band"] != "Missing":
            facts.append(f"gross household income: {home['income_band']} a year")

        heating = ["gas_boiler"] + [s for s, on in (("electric_direct", "electricheater" in present), ("plugin_electric", devices["plugin_heater"] > 0),
                                    ("solid_fuel", "woodburningstove" in present), ("other", "gasfire" in present)) if on]
        facts.append("gas central heating with a combi boiler, which also heats the hot water on demand (no tank); required to join the study")
        if (rooms["thermostat"] == "1").any():
            facts.append("main heating thermostat in: " + ", ".join(sorted(set(rooms.loc[rooms["thermostat"] == "1", "type"]))))
        valves = rooms.loc[(rooms["radiators"] == "1") & (rooms["trvs"] != ""), "trvs"]
        if len(valves):
            facts.append(f"rooms whose radiators all have thermostatic valves: {int((valves == 'All').sum())} of {len(valves)}")
        facts += kit_facts
        owned = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in devices.items() if n and k != "router")
        none = ", ".join(k.replace("_", " ") for k, n in devices.items() if not n)
        facts.append(f"appliances recorded: {owned}")
        if none:
            facts.append(f"none of these owned: {none}")
        facts.append("broadband router always on (required to join the study)")
        for field, text in (("smart_monitors", "home energy monitor"), ("smart_automation", "home automation")):
            if home[field]:
                facts.append(f"{text} at the start of the study: {home[field].lower()}")
        primary = by["person"][sid].query("primaryparticipant == '1'")["personid"]
        answers = by["responses"].get(sid)
        answers = answers[answers["personid"].isin(primary)] if answers is not None else None
        if answers is not None and len(answers):
            a = answers.iloc[0]
            if a["finances_managing_1d_initial"] not in ("", "Refused", "Don't know"):
                facts.append(f"financially: {a['finances_managing_1d_initial'].lower()}")
            facts += [f"respondent: {text}: {_rating(a[q])} out of 7" for q, text in RATINGS.items() if q in a and _rating(a[q])]
            facts += [f"the household {text}" for q, text in CHANGE.items() if a[q] == "True"]

        adults = [m for m in members if m.group == "adult"]
        chief = next((m for m in members if m.note and "highest earner" in m.note), adults[0] if len(adults) == 1 and not any(m.group == "unknown" for m in members) else None)
        out.append(Household(
            id=f"ideal:{sid}", dataset="ideal", source_id=sid, country="United Kingdom", region=region, timezone=ZONE,
            latitude=lat, longitude=lon, device_region="UK", n_people=residents, members=members, dwelling=dwelling,
            systems=Systems(space_heating=heating, water_heating=["gas_combi"], cooking=fuels), devices=devices, facts=facts,
            meta={"weather": REGIONS[region], "install_type": home["install_type"], "study_class": home["study_class"],
                  "cohort": home["cohortid"], "income_band": home["income_band"], "equivalised_income": home["equivalised_income"],
                  "urban_rural": home["urban_rural_name"], "build_era": home["build_era"],
                  "occupied_days": int(home["occupied_days"]), "occupied_nights": int(home["occupied_nights"]),
                  "employment_chief_earner": chief.work_status if chief else None, "inventory": raw,
                  "solar_pv": False,                             # study eligibility: no microgeneration
                  "exclude": [] if residents else ["number of residents not recorded"]}))
    return out


# ---------------------------------------------------------------- electricity

def _files(kind):
    with zipfile.ZipFile(SENSORS) as z:
        return sorted(n for n in z.namelist() if kind in n)


def minutes(name):
    """Per UTC minute (minutes since 1970): received seconds and mean W of one sensor file; cached."""
    cache = OUT / "minutes" / (name.split("/")[-1].replace(".csv.gz", "") + ".parquet")
    if not cache.exists():
        with zipfile.ZipFile(SENSORS) as z:
            data = gzip.decompress(z.read(name))
        t = pacsv.read_csv(pa.BufferReader(data), read_options=pacsv.ReadOptions(column_names=["t", "w"], use_threads=False),
                           convert_options=pacsv.ConvertOptions(column_types={"t": pa.timestamp("s"), "w": pa.float64()}))
        seconds, first = np.unique(t["t"].to_numpy().astype("datetime64[s]").astype(np.int64), return_index=True)
        watts, minute = t["w"].to_numpy()[first], seconds // MINUTE
        start = np.r_[0, np.nonzero(np.diff(minute))[0] + 1]
        n = np.diff(np.r_[start, len(minute)])
        frame = pd.DataFrame({"minute": minute[start], "n": n.astype(np.int16), "w": np.add.reduceat(watts, start) / n})
        cache.parent.mkdir(parents=True, exist_ok=True)
        part = cache.with_suffix(".part")
        frame.to_parquet(part, index=False)
        part.replace(cache)
    return pd.read_parquet(cache)


def hours(name):
    """Fully measured local clock hours of one home, and what was lost."""
    sid = re.search(r"home(\d+)_", name)[1]
    m = minutes(name)
    grid = np.arange(m["minute"].iloc[0] // 60 * 60, (m["minute"].iloc[-1] // 60 + 1) * 60)
    w = pd.Series(m["w"].to_numpy(), index=m["minute"]).reindex(grid)
    run = w.isna().groupby(w.notna().cumsum()).transform("sum")             # length of the gap a missing minute is in
    inner = w.interpolate(limit_area="inside")
    filled = w.where(w.notna() | (run > MAX_GAP_MIN), inner).to_numpy().reshape(-1, 60)
    start = pd.to_datetime(grid[::60] * MINUTE, unit="s", utc=True)
    full = ~np.isnan(filled).any(axis=1)
    fault = (start >= pd.Timestamp(SERVER_FAULT[0], tz="UTC")) & (start < pd.Timestamp(SERVER_FAULT[1], tz="UTC"))
    local = start.tz_convert(ZONE)
    change = np.isin(local.date, CLOCK_CHANGE_DAYS)
    ok = full & ~fault & ~change
    table = pd.DataFrame({"home": f"ideal:{sid}", "date": local.date[ok], "hour": local.hour[ok].astype(np.int8),
                          "kwh": (filled[ok].mean(axis=1) / 1000.0).astype(np.float32)})
    stats = {"home": sid, "first": str(local[0]), "last": str(local[-1]), "hours_spanned": len(start),
             "hours_without_data": int((w.notna().to_numpy().reshape(-1, 60).sum(axis=1) == 0).sum()), "hours_kept": len(table),
             "minutes_interpolated_in_kept": int(w.isna().to_numpy().reshape(-1, 60)[ok].sum())}
    return table, stats


def meter_check(args):
    """Mains of one home against real power (enhanced homes) and billing-meter readings."""
    name, real, readings = args
    m = minutes(name)
    out = {"home": re.search(r"home(\d+)_", name)[1]}
    if real:
        j = m.merge(minutes(real), on="minute", suffixes=("", "_real"))
        j = j[(j["n"] >= 30) & (j["n_real"] >= 8)]
        out.update(real_minutes=len(j), ratio_real=j["w"].sum() / j["w_real"].sum())
        for label, mask in (("under_200w", j["w_real"] < 200), ("above_2kw", j["w_real"] > 2000)):
            out[f"ratio_real_{label}"] = j["w"][mask].sum() / j["w_real"][mask].sum()
    if len(readings) > 1:
        first, last = readings.iloc[0], readings.iloc[-1]
        noon = lambda d: int(pd.Timestamp(d).timestamp()) // MINUTE + 720  # noqa: E731
        a, b = noon(first["date"]), noon(last["date"])
        part = m[m["minute"].between(a, b)]
        days = (b - a) / 1440
        if days >= 60 and len(part):
            per_day = (float(last["reading"]) - float(first["reading"])) / days
            out.update(meter_days=days, meter_coverage=len(part) / (b - a), meter_kwh_day=per_day,
                       mains_kwh_day=part["w"].mean() * 0.024)
            if 1 < per_day < 80 and 0.5 < out["mains_kwh_day"] / per_day < 2:      # else a misread or changed meter
                out["ratio_meter"] = out["mains_kwh_day"] / per_day
    return out


def main(workers=20):
    md = _metadata()
    hh = households(md)
    write_households(hh, OUT / "households.jsonl")
    mains = _files("electric-combined")
    real = {re.search(r"home(\d+)_", n)[1]: n for n in _files("electric-subcircuit_mains")}
    reads = md["meterreading"][md["meterreading"]["energytype"] == "electricity"].sort_values("date")
    reads = dict(list(reads.groupby("homeid")))
    with ProcessPoolExecutor(workers) as pool:
        results = list(pool.map(hours, mains))
        jobs = [(n, real.get(s), reads.get(s, [])) for n in mains for s in [re.search(r"home(\d+)_", n)[1]]]
        check = pd.DataFrame(list(pool.map(meter_check, jobs)))
    check.round(4).to_csv(OUT / "meter_check.csv", index=False)
    table = pd.concat([t for t, _ in results], ignore_index=True)
    table.to_parquet(OUT / "hourly.parquet", index=False)
    stats = pd.DataFrame([s for _, s in results])
    days = table.groupby(["home", "date"])["kwh"].agg(["sum", "size"])
    days = days[days["size"] == 24]["sum"]
    home_mean = days.groupby("home").mean()
    region = {h.id: h.region for h in hh}
    by_region = home_mean.groupby(home_mean.index.map(region)).agg(["size", "mean", "median"]).round(2)
    q = lambda s: {"homes": int(s.notna().sum()), "median": round(float(s.median()), 3), "p25": round(float(s.quantile(.25)), 3),  # noqa: E731
                   "p75": round(float(s.quantile(.75)), 3), "min": round(float(s.min()), 3), "max": round(float(s.max()), 3)}
    summary = {"households": len(hh), "by_region": {r: sum(h.region == r for h in hh) for r in REGIONS},
               "excluded": {h.id: h.meta["exclude"] for h in hh if h.meta["exclude"]},
               "homes_in_metadata": len(md["home"]), "homes_with_hours": int(table["home"].nunique()),
               "hours": len(table), "first_date": str(table["date"].min()), "last_date": str(table["date"].max()),
               "hours_spanned": int(stats["hours_spanned"].sum()), "hours_without_data": int(stats["hours_without_data"].sum()),
               "interpolated_minute_share": round(float(stats["minutes_interpolated_in_kept"].sum() / (60 * len(table))), 5),
               "complete_days": len(days), "homes_with_complete_days": len(home_mean),
               "kwh_day_mean_of_homes": round(float(home_mean.mean()), 2), "kwh_day_median_of_homes": round(float(home_mean.median()), 2),
               "kwh_day_by_region": by_region.to_dict("index"),
               "mains_to_real_power": q(check["ratio_real"]), "mains_to_real_power_under_200w": q(check["ratio_real_under_200w"]),
               "mains_to_real_power_above_2kw": q(check["ratio_real_above_2kw"]), "mains_to_billing_meter": q(check["ratio_meter"]),
               "dropped_days": [d.isoformat() for d in CLOCK_CHANGE_DAYS]}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main(*map(int, sys.argv[1:2]))
