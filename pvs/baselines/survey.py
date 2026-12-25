"""Survey rules: the fixed timetable with every intensity the survey reports set by a plain rule (no LLM, no statistics).

This is the bar for the LLM: if the LLM's behaviour model does not beat a direct reading of the same survey answers,
the LLM adds nothing beyond the survey. Rules (ASSUMPTIONS, the obvious reading of each answer):
- CER classes take their middle value: loads per day <1 / 1 / 2-3 / >3 -> 0.5 / 1 / 2.5 / 4; shower minutes per day
  <5 / 5-10 / 10-20 / >20 -> 3 / 7.5 / 15 / 30 (one shower per member a day, an equal share of the minutes; with
  both an electric and a pumped shower, the type is drawn in proportion to each one's minutes); use time <30 min / 30-60 min / 1-2 h / >2 h -> 15 / 45 / 90 / 150 min;
  screen hours <1 / 1-3 / 3-5 / >5 -> 0.5 / 2 / 4 / 6. The immersion runs its daily minutes from 06:00 with a timer,
  else from 17:00.
- RECON-SL hours last week are spread evenly over the week: duration devices run hours/7 a day; fixed-cycle devices
  get hours x 60 / cycle minutes uses a week; a device used 0 hours last week is not used; fans and air
  conditioners run their day hours centred on 12:00 and their night hours from 22:00 or early enough to end by 06:00,
  needing only someone at home; lights on per awake person = bulb-hours at night per day / (people x
  4 awake dark hours); a member at home for 120 of 168 hours or more is at home by day.
Everything the survey does not report stays as in the fixed timetable.
"""
from pvs import devices as D
from pvs.baselines import fixed
from pvs.behaviour.model import Activity, Timing, WaterHeaterPeriod, Window

W = lambda a, b: Window(earliest=a, latest=b)  # noqa: E731
LOADS = {"1": 0.5, "2": 1.0, "3": 2.5, "4": 4.0}
SHOWER_MIN = {"1": 3.0, "2": 7.5, "3": 15.0, "4": 30.0}
USE_MIN = {"1": 15.0, "2": 45.0, "3": 90.0, "4": 150.0}
SCREEN_H = {"1": 0.5, "2": 2.0, "3": 4.0, "4": 6.0}
HOME_BY_DAY_HOURS = 120.0
DARK_AWAKE_HOURS = 4.0


def _hhmm(minute):
    minute = int(minute) % 1440
    return f"{minute // 60:02d}:{minute % 60:02d}"


def _replace(model, device, new):
    model.activities = [a for a in model.activities if a.device != device] + new


def _daily(name, device, minutes, start, actor="any", **kw):
    """A daily use of `minutes`, split into sessions no longer than the device allows."""
    dev = D.get(device, "UK")
    cap = int(dev.max_minutes or 600)
    out, left, t = [], int(round(minutes)), start
    while left > 0:
        d = max(int(dev.min_minutes or 1), min(cap, left))
        out.append(Activity(name=f"{name} {len(out) + 1}", device=device, actor=actor, probability=1.0,
                            timing=Timing(window=W(_hhmm(t), _hhmm(t))), duration_min=(d, d), **kw))
        left -= d
        t += d + 30
    return out


def model_cer(household):
    m = fixed.model(household)
    usage = household.meta.get("usage") or {}
    for key, code in (usage.get("loads_per_day") or {}).items():
        if household.devices.get(key) and code in LOADS:
            _replace(m, key, [Activity(name=key, device=key, actor="any_adult", per_week=(7 * LOADS[code],) * 2,
                                       timing=Timing(window=W("09:00", "21:00")))])
    minutes = usage.get("minutes_per_day") or {}
    shower_min = {kind: SHOWER_MIN[minutes[shower]] for shower, kind in (("electric_shower", "electric"), ("pumped_shower", "pumped"))
                  if household.devices.get(shower) and minutes.get(shower) in SHOWER_MIN}
    if shower_min:
        # each member showers once a day for an equal share of the household's minutes; with both shower types, the
        # type is drawn in proportion to each type's minutes (two activities whose probabilities add to 1)
        total = sum(shower_min.values())
        each = max(2, min(30, int(round(total / len(m.members)))))
        showers = []
        for a in [a for a in m.activities if a.device == "shower"]:
            for kind, mins in shower_min.items():
                showers.append(a.model_copy(update={"name": f"{a.name} ({kind})", "shower_type": kind,
                                                    "probability": mins / total, "duration_min": (each, each)}))
        _replace(m, "shower", showers)
    if minutes.get("electric_cooker") in USE_MIN and household.devices.get("electric_hob"):
        total = USE_MIN[minutes["electric_cooker"]]
        _replace(m, "electric_hob", _daily("hob", "electric_hob", 0.6 * total, 17 * 60 + 30, "any_adult"))
        _replace(m, "electric_oven", _daily("oven", "electric_oven", 0.4 * total, 18 * 60, "any_adult"))
    if minutes.get("plugin_heater") in USE_MIN and household.devices.get("plugin_heater"):
        _replace(m, "plugin_heater", _daily("plug-in heater", "plugin_heater", USE_MIN[minutes["plugin_heater"]], 18 * 60,
                                            condition={"outdoor_below_c": 12}))
    if minutes.get("water_pump") in USE_MIN and household.devices.get("water_pump"):
        _replace(m, "water_pump", _daily("water pump", "water_pump", USE_MIN[minutes["water_pump"]], 8 * 60))
    if minutes.get("immersion_heater") in USE_MIN and household.devices.get("immersion_heater"):
        start = 6 * 60 if usage.get("immersion_timer") else 17 * 60
        end = start + USE_MIN[minutes["immersion_heater"]]
        m.hot_water.electric_heater_periods = [WaterHeaterPeriod(start=W(_hhmm(start), _hhmm(start)), end=W(_hhmm(end), _hhmm(end)))]
    screens = usage.get("screen_hours") or {}
    tv_hours = sum(SCREEN_H.get(screens.get(k), 0) for k in ("tv_small", "tv_large"))
    if household.devices.get("tv") and tv_hours:
        _replace(m, "tv", _daily("tv", "tv", 60 * tv_hours, 17 * 60))
    for key in ("desktop_pc", "laptop", "games_console"):
        if household.devices.get(key) and screens.get(key) in SCREEN_H:
            _replace(m, key, _daily(key, key, 60 * SCREEN_H[screens[key]], 19 * 60))
    return m


def _cooling(key, day_h, night_h, units, **kw):
    """Fan or air-conditioner hours last week as a daily run inside the survey's day (06:00-18:00, centred on 12:00)
    and night (18:00-06:00, from 22:00 or early enough to end by 06:00), all units together, needing only someone at
    home (people sleep through the night run)."""
    acts = []
    for hours, period in ((day_h, "day"), (night_h, "night")):
        minutes = min(12 * 60, hours * 60 / 7 / units)
        if minutes < 5:
            continue
        start = 12 * 60 - minutes / 2 if period == "day" else min(22 * 60, 30 * 60 - minutes)
        for a in _daily(f"{key} {'by day' if period == 'day' else 'at night'}", key, minutes, int(start), **kw):
            acts.append(a.model_copy(update={"presence": "anyone_home", "units": units}))
    return acts


def model_reconsl(household):
    usage = household.meta.get("usage") or {}
    home = usage.get("member_home_hours") or {}
    m = fixed.model(household)
    for member in m.members:
        if home.get(member.id, 0) >= HOME_BY_DAY_HOURS:
            stay = fixed._member(member.id, None)
            member.patterns = stay.patterns
    for key, hours in (usage.get("appliance_hours_week") or {}).items():
        if not household.devices.get(key) or key == "fridge":
            continue
        if hours <= 0:                                   # owned but not used last week
            _replace(m, key, [])
            continue
        dev = D.get(key, household.device_region)
        if dev.mode == "cycle":
            _replace(m, key, [Activity(name=key, device=key, actor="any_adult", per_week=(hours * 60 / dev.cycle_min,) * 2,
                                       timing=Timing(window=W("08:00", "20:00")))])
        elif dev.mode == "duration":
            per_day = hours * 60 / 7
            if per_day >= (dev.min_minutes or 1):
                _replace(m, key, _daily(key, key, per_day, 18 * 60 if key in ("tv", "set_top_box") else 9 * 60))
            else:
                d = int(dev.min_minutes or 5)
                _replace(m, key, [Activity(name=key, device=key, actor="any", per_week=(hours * 60 / d,) * 2,
                                           timing=Timing(window=W("08:00", "20:00")), duration_min=(d, d))])
    fans = usage.get("fan_hours_week") or {}
    for key, (day_h, night_h) in fans.items():
        units = household.devices.get(key, 0)
        if units:
            _replace(m, key, _cooling(key, day_h, night_h, units))
    ac = usage.get("ac_hours_week")
    if ac and household.devices.get("air_conditioner"):
        _replace(m, "air_conditioner", _cooling("air_conditioner", ac[0], ac[1], 1, setpoint_c=26))
    bulbs = usage.get("bulb_hours_week")
    if bulbs and household.n_people:
        per_person = bulbs[1] / 7 / (household.n_people * DARK_AWAKE_HOURS)
        m.lighting.lights_per_awake_person = (min(6.0, per_person),) * 2
    return m


def model(household):
    return {"cer": model_cer, "reconsl": model_reconsl}.get(household.dataset, fixed.model)(household)
