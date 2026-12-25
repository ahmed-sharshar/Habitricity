"""Fixed timetable: one timetable for every household (the no-knowledge baseline), as a behaviour model.

The same rules for every country: adults who are at home by day (where the survey says so) stay home, the others are
out 08:30-17:30 on weekdays; children are at school 08:45-15:30 on weekdays; everyone sleeps 23:00-07:00. Every owned
appliance gets one plain use pattern; fans and air coolers run while someone is home and it is hot. Unrecorded devices
get a fixed default inventory.
"""
from pvs import devices as D
from pvs.behaviour.model import (Activity, BehaviourModel, DayPattern, Heating, HeatingPeriod, HotWater, Lighting,
                                 MemberModel, Segment, Timing, WaterHeaterPeriod, Window, WEEKDAYS)

W = lambda a, b: Window(earliest=a, latest=b)  # noqa: E731
WEEKEND = ["Sat", "Sun"]
DEFAULT_OWNERSHIP = {"UK": {"fridge_freezer": 1, "kettle": 1, "microwave": 1, "toaster": 1, "iron": 1, "vacuum": 1},
                     "IN": {}, "MG": {}, "JP": {}, "UY": {}, "ZA": {}}
# MG: mini-grid homes light with small LED bulbs (the MG led_lamp row). JP and UY: lamp mixes of national surveys, partly
# ASSUMPTION: JP LED 35% of points in 2017-18, the rest 57% fluorescent fixtures, 20% CFL, 23% incandescent; UY LED 39,
# CFL 46, incandescent 10, tube 3, halogen 2%, interpolated to mid-2019
DEFAULT_LAMPS = {"UK": {"cfl": 0.5, "incandescent": 0.5}, "IN": {"tube": 0.4, "cfl": 0.3, "led": 0.3}, "MG": {"led": 1.0},
                 "JP": {"led": 0.35, "tube": 0.37, "cfl": 0.13, "incandescent": 0.15},
                 "UY": {"led": 0.39, "cfl": 0.46, "incandescent": 0.10, "tube": 0.03, "halogen": 0.02},
                 # ZA: 2008-11 mix averaged over the 21 DELM sites (ASSUMPTION)
                 "ZA": {"cfl": 0.47, "incandescent": 0.45, "halogen": 0.04, "tube": 0.04}}


def _day(state_by_day):
    return [Segment(state="asleep", until=W("06:55", "07:05"))] + state_by_day + [
        Segment(state="asleep", until="24:00")]


def _member(mid, out_window):
    week = DayPattern(name="weekday", days=list(WEEKDAYS), weight=1.0, timeline=_day(
        [Segment(state="home", until=W(out_window[0], out_window[0])),
         Segment(state="away", until=W(out_window[1], out_window[1])),
         Segment(state="home", until=W("22:55", "23:05"))] if out_window else
        [Segment(state="home", until=W("22:55", "23:05"))]))
    end = DayPattern(name="weekend", days=WEEKEND, weight=1.0,
                     timeline=_day([Segment(state="home", until=W("22:55", "23:05"))]))
    return MemberModel(id=mid, persona="fixed timetable", patterns=[week, end])


def model(household):
    region = household.device_region
    day_adults = household.meta.get("day_adults")
    adults = [m for m in household.members if m.group in ("adult", "unknown")]
    members = []
    for i, m in enumerate(household.members):
        if m.group == "child":
            members.append(_member(m.id, ("08:45", "15:30")))
        else:
            home_by_day = (day_adults is not None and i < day_adults) or (
                len(adults) == 1 and household.meta.get("employment_chief_earner") in ("retired", "unemployed", "carer"))
            members.append(_member(m.id, None if home_by_day else ("08:30", "17:30")))
    owned = dict(household.devices)
    ownership = {k: v for k, v in DEFAULT_OWNERSHIP[region].items() if k not in owned}
    has = lambda k: (owned.get(k) or ownership.get(k) or 0) > 0  # noqa: E731
    acts = []
    if has("kettle"):
        acts += [Activity(name=f"kettle {t}", device="kettle", actor="any", probability=1.0, timing=Timing(window=W(t, t)))
                 for t in ("07:15", "13:00", "18:00", "21:00")]
    for hob in [k for k in ("electric_hob", "hotplate") if has(k)][:1]:                # ZA: a two-plate hotplate
        acts.append(Activity(name="dinner on the hob", device=hob, actor="any_adult", probability=1.0,
                             timing=Timing(window=W("18:00", "18:00")), duration_min=(30, 30)))
    if has("electric_oven"):
        acts.append(Activity(name="oven", device="electric_oven", actor="any_adult", probability=0.4,
                             timing=Timing(window=W("18:00", "18:00")), duration_min=(45, 45)))
    if has("microwave"):
        acts.append(Activity(name="microwave", device="microwave", actor="any", probability=1.0,
                             timing=Timing(window=W("12:30", "12:30")), duration_min=(4, 4)))
    if has("toaster"):
        acts.append(Activity(name="toast", device="toaster", actor="any", probability=1.0,
                             timing=Timing(window=W("07:20", "07:20"))))
    if has("mixer_grinder"):
        acts.append(Activity(name="mixer", device="mixer_grinder", actor="any_adult", probability=1.0,
                             timing=Timing(window=W("08:00", "08:00")), duration_min=(5, 5)))
    for key, start, minutes in (("tv", "19:00", 180), ("desktop_pc", "20:00", 60), ("laptop", "20:00", 60),
                                ("games_console", "19:00", 60)):
        if has(key):
            acts.append(Activity(name=key, device=key, actor="any", probability=1.0, timing=Timing(window=W(start, start)),
                                 duration_min=(minutes, minutes)))
    for key, per_week in (("washing_machine", (4, 4)), ("dishwasher", (5, 5)), ("tumble_dryer", (2, 2))):
        if has(key):
            acts.append(Activity(name=key, device=key, actor="any_adult", per_week=per_week, timing=Timing(window=W("19:00", "19:00"))))
    if has("iron"):
        acts.append(Activity(name="ironing", device="iron", actor="any_adult", per_week=(2, 2),
                             timing=Timing(window=W("20:00", "20:00")), duration_min=(30, 30)))
    if has("vacuum"):
        acts.append(Activity(name="vacuuming", device="vacuum", actor="any_adult", per_week=(2, 2),
                             timing=Timing(window=W("10:00", "10:00")), days=WEEKEND, duration_min=(20, 20)))
    shower = "electric" if has("electric_shower") else "pumped" if has("pumped_shower") else "mixer"
    for m in members:
        acts.append(Activity(name=f"{m.id} shower", device="shower", actor=m.id, probability=1.0, shower_type=shower,
                             timing=Timing(anchor="wake", offset_min=(10, 10)), duration_min=(7, 7)))
    for key in ("ceiling_fan", "pedestal_fan", "air_cooler"):
        if has(key):
            acts.append(Activity(name=key, device=key, actor="any", mode="while_present", presence="anyone_home",
                                 timing=Timing(), units=owned.get(key, 1), condition={"outdoor_above_c": 28}))
    if has("exhaust_fan"):
        acts.append(Activity(name="exhaust fan", device="exhaust_fan", actor="any_adult", probability=1.0,
                             timing=Timing(window=W("18:00", "18:00")), duration_min=(30, 30)))
    for key in [k for k in D.AC_KEYS if has(k)]:
        acts.append(Activity(name="air conditioner" + ("" if key == "air_conditioner" else " (large)"), device=key,
                             actor="any", mode="while_present", presence="anyone_home",
                             timing=Timing(window=W("22:00", "06:00")), setpoint_c=26, condition={"outdoor_above_c": 30}))
    if has("plugin_heater"):
        acts.append(Activity(name="plug-in heater", device="plugin_heater", actor="any", probability=1.0,
                             timing=Timing(window=W("19:00", "19:00")), duration_min=(60, 60), condition={"outdoor_below_c": 10}))
    systems = set(household.systems.space_heating) - {"none", "plugin_electric"}
    heating = Heating(periods=[HeatingPeriod(start=W("07:00", "07:00"), end=W("09:00", "09:00"), setpoint_c=20),
                               HeatingPeriod(start=W("17:00", "17:00"), end=W("23:00", "23:00"), setpoint_c=20)]
                      if systems else [])
    water = set(household.systems.water_heating)
    boiler = bool(water & {"boiler", "gas", "oil", "solid_fuel"})
    electric = any(has(k) for k in D.TANK_KEYS)
    hot = HotWater(boiler_periods=[WaterHeaterPeriod(start=W("06:00", "06:00"), end=W("08:00", "08:00")),
                                   WaterHeaterPeriod(start=W("17:00", "17:00"), end=W("19:00", "19:00"))] if boiler else [],
                   electric_heater_periods=[WaterHeaterPeriod(start=W("06:00", "06:00"), end=W("07:00", "07:00"))]
                   if electric and not boiler else [])
    points = None if household.light_points else 2 * (household.dwelling.bedrooms or household.dwelling.rooms or 3) + 6
    lighting = Lighting(lights_per_awake_person=(1, 1), light_points=points,
                        lamp_mix=None if household.meta.get("lamp_mix") else DEFAULT_LAMPS[region])
    return BehaviourModel(household_id=household.id, notes="fixed timetable baseline", ownership=ownership,
                          members=members, activities=acts, heating=heating, hot_water=hot, lighting=lighting)
