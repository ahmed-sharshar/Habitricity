"""Usage targets: what a household's own survey says about how much it uses a device, as checkable bands.

The verifier compares a behaviour model with these bands (rule Q2), so a model cannot ignore the survey's usage
answers. A self-report covers one week ("last week") or a "typical day" and is rough: across RECON-SL development homes
the answers priced at library ratings give 0.87 of metered energy at the median, but a quarter give under 0.61 and a
tenth over 1.7. So there are two bands: outside the target band the model gets a warning; only outside the wider hard
band is it rejected. A single noisy answer can then not force several kWh a day.

- RECON-SL hours used last week (whole household, all units): target [min(h/2, h-1), max(2h, h+1)], hard
  [min(h/3, h-2), max(3h, h+2)]; for a fixed-cycle device both lower ends are capped at 80% of what 42 uses a week can
  give (a 3-minute kettle "used 7 hours" would need 140 boils a week).
- RECON-SL fan and air-conditioner hours per fan type (fan-hours, all units): the weekly total with the same bands; the
  split by day and at night only warns, with day = 06:00-18:00 and night = 18:00-06:00 (ASSUMPTION: the survey does not
  define them; Colombo's sunrise and sunset stay near 06:00 and 18:00 all year, but a fan left on until people wake at
  07:00 is "night" to them). Checked in every season: season means differ by about 2 C in Sri Lanka.
- CER answer classes for a typical day (whole household): target = the class widened by a third below and a half above,
  hard = a third of its lower end to three times its upper end: loads <1 / 1 / 2-3 / >3 a day; electric-shower minutes
  <5 / 5-10 / 10-20 / >20; electric cooker (hob and oven) minutes <30 / 30-60 / 60-120 / >120; screen hours <1 / 1-3 /
  3-5 / >5 a day.
Not checked: heaters, the immersion and cold appliances (season or thermostat decide), and lights (the engine decides).
"""
from dataclasses import dataclass

import numpy as np

from pvs import devices as D

SEASONAL = {"fridge", "freezer_upright", "freezer_chest", "fridge_freezer", "plugin_heater", "geyser",
            "immersion_heater", "air_conditioner", "ceiling_fan", "pedestal_fan", "exhaust_fan", "air_cooler",
            "air_conditioner_large", "ecocute", "electric_carpet", "kotatsu", "heated_toilet_seat"}     # JP keys
LOADS_DAY = {"1": (0.0, 1.0), "2": (1.0, 1.0), "3": (2.0, 3.0), "4": (3.0, 4.0)}
SHOWER_MIN = {"1": (0.0, 5.0), "2": (5.0, 10.0), "3": (10.0, 20.0), "4": (20.0, 60.0)}
COOKER_MIN = {"1": (0.0, 30.0), "2": (30.0, 60.0), "3": (60.0, 120.0), "4": (120.0, 240.0)}
SCREEN_H = {"1": (0.0, 1.0), "2": (1.0, 3.0), "3": (3.0, 5.0), "4": (5.0, 8.0)}
LABEL = {"loads": {"1": "less than 1 load", "2": "1 load", "3": "2-3 loads", "4": "more than 3 loads"},
         "shower": {"1": "less than 5 minutes", "2": "5-10 minutes", "3": "10-20 minutes", "4": "over 20 minutes"},
         "cooker": {"1": "less than 30 minutes", "2": "30-60 minutes", "3": "1-2 hours", "4": "over 2 hours"},
         "screen": {"1": "less than 1 hour", "2": "1-3 hours", "3": "3-5 hours", "4": "more than 5 hours"}}
LOW, HIGH = 2 / 3, 1.5                                      # target widening of a CER class
HARD_LOW, HARD_HIGH = 1 / 3, 3.0                            # hard widening of a CER class
MAX_PER_WEEK = 42                                           # verifier rule A3
SHOWER_DEVICES = {"electric_shower": "shower:electric", "pumped_shower": "shower:pumped"}   # showers booked on the device
DAY = (6 * 60, 18 * 60)                                     # RECON-SL "daytime" (ASSUMPTION, see the docstring)


@dataclass
class Target:
    devices: tuple                  # device keys; "shower:electric" counts electric-shower minutes
    measure: str                    # hours_week | uses_week | minutes_day | hours_day
    low: float                      # target band: a warning outside it
    high: float
    hard_low: float                 # hard band: an error outside it
    hard_high: float
    fact: str                       # the survey answer, as the planner saw it
    period: str | None = None       # "day" | "night" | None (all day)

    def unit(self):
        return {"hours_week": "hours a week", "uses_week": "uses a week", "minutes_day": "minutes a day",
                "hours_day": "hours a day"}[self.measure]


def _hours_band(h, cycle_min=None):
    low, hard_low = max(0.0, min(h / 2, h - 1)), max(0.0, min(h / 3, h - 2))
    if cycle_min:                                    # reachable within the verifier's 42 uses a week
        cap = 0.8 * MAX_PER_WEEK * cycle_min / 60
        low, hard_low = min(low, cap), min(hard_low, cap)
    return low, max(2 * h, h + 1), hard_low, max(3 * h, h + 2)


def _class_band(band):
    lo, hi = band
    return lo * LOW, hi * HIGH, lo * HARD_LOW, hi * HARD_HIGH


def targets(household):
    usage = household.meta.get("usage") or {}
    owned = household.devices
    out = []
    if household.dataset == "reconsl":
        for key, h in sorted((usage.get("appliance_hours_week") or {}).items()):
            if key in SEASONAL or not owned.get(key):
                continue
            dev = D.get(key, household.device_region)
            if dev.mode not in ("cycle", "duration"):        # always on (router, CCTV): nothing to check
                continue
            out.append(Target((key,), "hours_week", *_hours_band(h, dev.cycle_min if dev.mode == "cycle" else None),
                              f"{key} used about {h:g} hours in total last week"))
        cooling = dict(usage.get("fan_hours_week") or {})
        if usage.get("ac_hours_week") and owned.get("air_conditioner"):
            cooling["air_conditioner"] = usage["ac_hours_week"]
        for key, (day_h, night_h) in sorted(cooling.items()):
            if not owned.get(key):
                continue
            out.append(Target((key,), "hours_week", *_hours_band(day_h + night_h),
                              f"{key}: on about {day_h + night_h:g} hours in total over all units last week "
                              f"({day_h:g} by day, {night_h:g} at night)"))
            for period, h in (("day", day_h), ("night", night_h)):      # the split only warns: its boundary is assumed
                when = "by day (06:00-18:00)" if period == "day" else "at night (18:00-06:00)"
                out.append(Target((key,), "hours_week", *_hours_band(h),
                                  f"{key}: on about {h:g} hours {when} in total over all units last week", period))
    elif household.dataset == "cer":
        for key, code in sorted((usage.get("loads_per_day") or {}).items()):
            if owned.get(key) and code in LOADS_DAY:
                lo, hi, hlo, hhi = _class_band(LOADS_DAY[code])
                out.append(Target((key,), "uses_week", 7 * lo, 7 * hi, 7 * hlo, 7 * hhi,
                                  f"{key}: {LABEL['loads'][code]} a day typically (whole household)"))
        minutes = usage.get("minutes_per_day") or {}
        for shower, kind in (("electric_shower", "electric"), ("pumped_shower", "pumped")):
            if owned.get(shower) and minutes.get(shower) in SHOWER_MIN:
                out.append(Target((f"shower:{kind}",), "minutes_day", *_class_band(SHOWER_MIN[minutes[shower]]),
                                  f"{kind} shower use on a typical day: {LABEL['shower'][minutes[shower]]} (whole household)"))
        cooker = tuple(k for k in ("electric_hob", "electric_oven") if owned.get(k))
        if cooker and minutes.get("electric_cooker") in COOKER_MIN:
            out.append(Target(cooker, "minutes_day", *_class_band(COOKER_MIN[minutes["electric_cooker"]]),
                              f"electric cooker (hob and oven) use on a typical day: {LABEL['cooker'][minutes['electric_cooker']]}"))
        screens = usage.get("screen_hours") or {}
        tv = [SCREEN_H[c] for k, c in screens.items() if k.startswith("tv") and c in SCREEN_H]
        if owned.get("tv") and tv:
            band = (sum(b[0] for b in tv), sum(b[1] for b in tv))
            out.append(Target(("tv",), "hours_day", *_class_band(band), "TV use: " + " plus ".join(
                LABEL["screen"][c] for k, c in sorted(screens.items()) if k.startswith("tv") and c in SCREEN_H) + " a day (all TVs)"))
        for key in ("desktop_pc", "laptop"):
            if owned.get(key) and screens.get(key) in SCREEN_H:
                out.append(Target((key,), "hours_day", *_class_band(SCREEN_H[screens[key]]),
                                  f"{key} use: {LABEL['screen'][screens[key]]} a day"))
    return out


def _key(device, shower_type=None):
    return SHOWER_DEVICES.get(device) or (f"shower:{shower_type or 'mixer'}" if device == "shower" else device)


def _in_period(start, end, period):
    """Minutes of [start, end) (wrapping at midnight) inside the period."""
    minute = np.arange(start, end) % 1440
    day = (minute >= DAY[0]) & (minute < DAY[1])
    return int(day.sum() if period == "day" else (~day).sum())


def measure(target, model, days, region):
    """The target's quantity for a behaviour model. Without a period, events count at their expected rate (uses a week
    times mean minutes per use, times units), so a rare use is not judged on a lucky or unlucky sample; uses that follow
    presence (while_present) are averaged over the sampled days. With a period (day or night), every use is taken from
    the sampled days, because only they say when it ran. Dropped uses are rule D1's business, not this one's."""
    n = max(1, len(days))
    if target.period:
        minutes = sum(_in_period(e.start, e.end, target.period) * e.units for d in days for e in d.events
                      if _key(e.device, e.shower_type) in target.devices) / n
        return {"hours_week": minutes / 60 * 7, "minutes_day": minutes, "hours_day": minutes / 60}[target.measure]
    minutes = uses = 0.0
    for act in model.activities:
        if act.mode != "event" or _key(act.device, act.shower_type) not in target.devices:
            continue
        per_week = (sum(act.per_week) / 2 if act.per_week is not None
                    else (act.probability if act.probability is not None else 1.0) * len(act.days))
        if act.device in ("shower", "bath", "hot_water"):
            each, units = sum(act.duration_min or (5, 10)) / 2, 1
        else:
            dev = D.get(act.device, region)
            each = round(dev.cycle_min) if dev.mode == "cycle" else sum(act.duration_min or (dev.min_minutes or 10,) * 2) / 2
            units = 1 if _key(act.device).startswith("shower:") else act.units
        minutes += per_week * each * units / 7
        uses += per_week / 7
    presence = {a.name for a in model.activities if a.mode == "while_present"}
    for d in days:
        for e in d.events:
            if e.activity in presence and _key(e.device, e.shower_type) in target.devices:
                minutes += (e.end - e.start) * e.units / n
    return {"hours_week": minutes / 60 * 7, "uses_week": uses * 7, "minutes_day": minutes,
            "hours_day": minutes / 60}[target.measure]
