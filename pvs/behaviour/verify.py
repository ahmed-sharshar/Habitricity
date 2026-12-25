"""Deterministic checks of a behaviour model against its household.

Errors block a model and go back to the planner as concrete counterexamples; warnings are reported only. Static rules
check the model itself; dynamic rules sample days and check what the model actually produces (survey daytime presence,
activities that cannot happen because nobody is home).
"""
import json
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
from pydantic import ValidationError

from pvs import devices as D
from pvs.behaviour.model import DAYS, WATER_USES, BehaviourModel, effective_household, minutes
from pvs.behaviour.sampler import ASLEEP, HOME, WET, Sampler, owned_counts
from pvs.behaviour.targets import measure, targets

SLEEP_HOURS = (4.0, 14.0)           # error outside
SLEEP_TYPICAL = (6.0, 11.0)         # warning outside
DROP_SHARE = 0.25                   # error if more than this share of an activity's uses cannot happen
DAYTIME = (9 * 60, 17 * 60)         # survey "at home during the day": at least 5 h inside 09:00-17:00
DAYTIME_MIN = 5 * 60
DAYTIME_TOLERANCE = 0.5             # persons, mean over sampled weekdays
CHECK_DAYS = 28                     # days sampled for the dynamic rules
HEATING_SYSTEMS = {"gas_boiler", "oil_boiler", "electric_storage", "electric_direct", "heat_pump", "solid_fuel", "other",
                   "renewable"}
# homes whose electric heating warms single rooms, not the whole home (Tokyo and Uruguay: room air conditioners and
# portable heaters; South Africa: portable heaters, bar heaters and electric blankets; country cards JP, UY, ZA): a
# whole-home electric system with heating periods double-counts or inflates their heating (rule H3)
ROOM_HEATING_REGIONS = {"JP", "UY", "ZA"}
WHOLE_HOME_ELECTRIC = {"heat_pump", "electric_direct", "electric_storage"}
BOILER_WATER = {"boiler", "gas", "oil", "solid_fuel", "gas_combi"}
LAMPS = {"led": "led_lamp", "cfl": "cfl_lamp", "incandescent": "incandescent_lamp", "halogen": "halogen_lamp",
         "tube": "tube_lamp"}


@dataclass
class Violation:
    code: str
    message: str
    severity: str = "error"

    def __str__(self):
        return f"[{self.code}] {self.message}"


def parse(text_or_dict):
    """Parse a model; schema problems come back as S violations instead of exceptions."""
    try:
        data = json.loads(text_or_dict) if isinstance(text_or_dict, str) else text_or_dict
        return BehaviourModel.model_validate(data), []
    except json.JSONDecodeError as e:
        return None, [Violation("S0", f"not valid JSON: {e}")]
    except ValidationError as e:
        return None, [Violation("S1", f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}") for err in e.errors()[:30]]


def correct(household, model):
    """Enforce recorded survey facts the planner contradicted, instead of asking it again: a device the survey recorded
    keeps the survey's count (an ownership entry for it is dropped; uses of a device recorded as 0 are removed), and
    electric water heating is removed when the home has no immersion heater or geyser. Returns the corrected model and
    one C1 warning per correction, so every change is visible in the trace."""
    notes, data = [], model.model_dump()
    for key in [k for k in data["ownership"] if k in household.devices]:
        if data["ownership"][key] != household.devices[key]:
            notes.append(Violation("C1", f"ownership: '{key}' set to the survey's {household.devices[key]}, not "
                                         f"{data['ownership'][key]}", "warning"))
        del data["ownership"][key]
    absent = {k for k, n in household.devices.items() if n == 0}
    kept = []
    for act in data["activities"]:
        if act["device"] in absent:
            notes.append(Violation("C1", f"activity '{act['name']}' removed: the survey records no '{act['device']}'", "warning"))
        else:
            kept.append(act)
    data["activities"] = kept
    owned = owned_counts(household, BehaviourModel.model_validate(data))
    hw = data["hot_water"]
    if not any(owned.get(k) for k in D.TANK_KEYS) and (hw["electric_heater_periods"] or hw["electric_heater_always_on"]):
        hw["electric_heater_periods"], hw["electric_heater_always_on"] = [], False
        notes.append(Violation("C1", "electric water heating removed: the home has no immersion heater or geyser", "warning"))
    return (BehaviourModel.model_validate(data), notes) if notes else (model, [])


def _window_ok(w, where, out):
    if minutes(w.earliest) > minutes(w.latest):
        out.append(Violation("T1", f"{where}: window {w.earliest}-{w.latest} ends before it starts"))


def static(household, model):
    household = effective_household(household, model)          # systems the planner declared where none were recorded
    out = []
    catalogue = set(D.catalogue(household.device_region))       # the region's menu: a JP-only device in a UK plan is A1, not a crash
    roster = {m.id: m for m in household.members}
    ids = [m.id for m in model.members]
    # an assumed roster (no members recorded, pvs/data/assumed.py) is a typical size, not this home's: the planner may
    # keep a non-empty subset of it (one person living alone); a recorded roster must be kept exactly
    subset_ok = household.meta.get("assumed_roster") and ids and set(ids) <= set(roster)
    if (sorted(ids) != sorted(roster) and not subset_ok) or len(set(ids)) != len(ids):
        out.append(Violation("M1", f"members must be exactly the roster {sorted(roster)}"
                                   f"{' (or, as it is assumed, some of it)' if household.meta.get('assumed_roster') else ''}; "
                                   f"the model has {ids}"))
    roster = {k: v for k, v in roster.items() if k in ids} if subset_ok else roster
    for member in model.members:
        for day in DAYS:
            total = sum(p.weight for p in member.patterns if day in p.days)
            if abs(total - 1) > 0.01:
                out.append(Violation("M2", f"{member.id}: pattern weights for {day} sum to {total:.2f}, not 1"))
        for p in member.patterns:
            where = f"{member.id} pattern '{p.name}'"
            if p.timeline[-1].until != "24:00":
                out.append(Violation("M3", f"{where}: the last segment must end at '24:00'"))
            prev = None
            for i, seg in enumerate(p.timeline):
                if i and seg.state == p.timeline[i - 1].state:
                    out.append(Violation("M3", f"{where}: segments {i} and {i + 1} have the same state '{seg.state}'; merge them"))
                if seg.until == "24:00":
                    if i < len(p.timeline) - 1:
                        out.append(Violation("M3", f"{where}: only the last segment may end at '24:00'"))
                    continue
                _window_ok(seg.until, where, out)
                if prev and (minutes(seg.until.earliest) < minutes(prev.earliest) or minutes(seg.until.latest) < minutes(prev.latest)):
                    out.append(Violation("M3", f"{where}: segment {i + 1} ends ({seg.until.earliest}-{seg.until.latest}) "
                                               f"before segment {i} ({prev.earliest}-{prev.latest}); segments must be in time order"))
                prev = seg.until
            sleep = _expected_sleep(p)
            if not SLEEP_HOURS[0] <= sleep <= SLEEP_HOURS[1]:
                out.append(Violation("M4", f"{where}: about {sleep:.1f} h asleep; must be {SLEEP_HOURS[0]:.0f}-{SLEEP_HOURS[1]:.0f} h"))
            elif not SLEEP_TYPICAL[0] <= sleep <= SLEEP_TYPICAL[1]:
                out.append(Violation("M4", f"{where}: about {sleep:.1f} h asleep", "warning"))

    owned = owned_counts(household, model)
    for key, n in model.ownership.items():
        if key not in catalogue:
            out.append(Violation("O1", f"ownership: '{key}' is not in the device menu"))
        elif key in household.devices:
            out.append(Violation("O2", f"ownership: '{key}' was recorded by the survey ({household.devices[key]}); do not re-declare it"))
        elif not 0 <= n <= 10:
            out.append(Violation("O3", f"ownership: {n} x '{key}' is outside 0-10"))

    adults = [m for m in household.members if m.group in ("adult", "unknown")]
    for act in model.activities:
        where = f"activity '{act.name}'"
        if act.device not in WATER_USES and act.device not in catalogue:
            out.append(Violation("A1", f"{where}: '{act.device}' is not in the device menu"))
            continue
        if act.device not in WATER_USES and owned.get(act.device, 0) < 1:
            out.append(Violation("A1", f"{where}: the home has no '{act.device}'" +
                                 (" (the survey recorded 0)" if act.device in household.devices else
                                  " (declare it in ownership if this household is likely to have one)")))
        elif act.device not in WATER_USES and act.units > owned.get(act.device, 0):
            out.append(Violation("A6", f"{where}: {act.units} units at once but the home has {owned.get(act.device, 0)}"))
        if act.actor not in ("any", "any_adult") and act.actor not in roster:
            out.append(Violation("A2", f"{where}: actor '{act.actor}' is not a member"))
        if act.actor == "any_adult" and not adults:
            out.append(Violation("A2", f"{where}: the household has no adult"))
        if act.mode == "event" and (act.probability is None) == (act.per_week is None):
            out.append(Violation("A3", f"{where}: give exactly one of probability or per_week"))
        if act.per_week is not None and not 0 <= min(act.per_week) <= max(act.per_week) <= 7 * 6:
            out.append(Violation("A3", f"{where}: per_week {act.per_week} is not a range between 0 and 42"))
        t = act.timing
        if act.mode == "event" and (t.window is None) == (t.anchor is None):
            out.append(Violation("A4", f"{where}: timing needs exactly one of window or anchor"))
        if t.anchor is not None and t.offset_min is None:
            out.append(Violation("A4", f"{where}: an anchored timing needs offset_min"))
        if t.anchor_member is not None and t.anchor_member not in roster:
            out.append(Violation("A4", f"{where}: anchor_member '{t.anchor_member}' is not a member"))
        if act.mode == "while_present" and t.anchor is not None:
            out.append(Violation("A4", f"{where}: while_present uses a window (or none), not an anchor"))
        if act.presence == "actor_asleep" and (act.mode != "while_present" or act.actor not in roster):
            out.append(Violation("A10", f"{where}: presence 'actor_asleep' needs mode while_present and a member id as actor"))
        if act.device in WATER_USES:
            if act.device == "shower":
                kind = act.shower_type or "mixer"
                need = {"electric": "electric_shower", "pumped": "pumped_shower"}.get(kind)
                if need and owned.get(need, 0) < 1:
                    out.append(Violation("A8", f"{where}: shower_type '{kind}' needs a {need.replace('_', ' ')}, which the home does not have"))
            continue
        dev = D.get(act.device, household.device_region)
        if act.mode == "event" and dev.mode in ("duration", "thermal"):
            if act.duration_min is None:
                out.append(Violation("A5", f"{where}: '{act.device}' needs duration_min"))
            elif dev.min_minutes is not None and (min(act.duration_min) < dev.min_minutes or max(act.duration_min) > dev.max_minutes):
                out.append(Violation("A5", f"{where}: duration {act.duration_min} min outside {dev.min_minutes:.0f}-{dev.max_minutes:.0f} for '{act.device}'"))
        if act.delay_start and act.device not in WET:
            out.append(Violation("A7", f"{where}: delay_start is only for {', '.join(WET)}"))
        if act.setpoint_c is not None and act.device not in D.AC_KEYS:      # message unchanged since the JP keys came in
            out.append(Violation("A9", f"{where}: setpoint_c is only for air_conditioner"))
        if act.device in D.AC_KEYS and act.setpoint_c is not None and not 18 <= act.setpoint_c <= 30:
            out.append(Violation("A9", f"{where}: air-conditioner set point {act.setpoint_c} outside 18-30 C"))

    systems = set(household.systems.space_heating)
    if (household.device_region in ROOM_HEATING_REGIONS and model.heating.periods
            and set(household.systems.space_heating) & WHOLE_HOME_ELECTRIC):
        out.append(Violation("H3", "here electric heating warms single rooms (the room air conditioner is the heat pump): "
                                   "remove the heat_pump, electric_direct or electric_storage space-heating system and its heating "
                                   "periods, and write the heating as air-conditioner activities (condition outdoor_below_c, "
                                   "setpoint_c) or heater activities with the hours the card gives"))
    if model.heating.periods and not systems & HEATING_SYSTEMS:
        out.append(Violation("H1", f"heating periods given, but the home's space heating is {sorted(systems) or 'not recorded'}"))
    for p in model.heating.periods:
        _window_ok(p.start, "heating period start", out)
        _window_ok(p.end, "heating period end", out)
        if not 10 <= p.setpoint_c <= 26:
            out.append(Violation("H2", f"heating set point {p.setpoint_c} outside 10-26 C"))
    electric_water = sum(owned.get(k, 0) for k in D.TANK_KEYS)
    if (model.hot_water.electric_heater_periods or model.hot_water.electric_heater_always_on) and electric_water < 1:
        out.append(Violation("W1", "electric water-heater use given, but the home has no immersion heater or geyser"))
    if model.hot_water.boiler_periods and not set(household.systems.water_heating) & BOILER_WATER:
        out.append(Violation("W2", f"boiler hot-water periods given, but water heating is {household.systems.water_heating}"))

    light = model.lighting
    points = household.light_points or light.light_points or 0
    if light.night_lights and light.night_lights > points:
        out.append(Violation("L5", f"lighting.night_lights {light.night_lights} is more than the {points} light points"))
    if household.light_points is None and not light.light_points:
        out.append(Violation("L1", "lighting.light_points is required: the survey did not record the number of light points"))
    if not household.meta.get("lamp_mix") and not light.lamp_mix:
        out.append(Violation("L4", "lighting.lamp_mix is required: the survey did not record the lamp types"))
    if light.lamp_mix is not None:
        bad = [k for k in light.lamp_mix if k not in LAMPS]
        if bad:
            out.append(Violation("L2", f"lamp_mix types {bad} not in {sorted(LAMPS)}"))
        elif abs(sum(light.lamp_mix.values()) - 1) > 0.02:
            out.append(Violation("L2", f"lamp_mix shares sum to {sum(light.lamp_mix.values()):.2f}, not 1"))
    lo, hi = light.lights_per_awake_person
    if not 0 <= lo <= hi <= 6:
        out.append(Violation("L3", f"lights_per_awake_person {light.lights_per_awake_person} is not a range within 0-6"))
    return out


def _expected_sleep(pattern):
    """Hours asleep with every transition at the middle of its window."""
    start, total = 0, 0.0
    for i, seg in enumerate(pattern.timeline):
        end = 1440 if seg.until == "24:00" else (minutes(seg.until.earliest) + minutes(seg.until.latest)) / 2
        if seg.state == "asleep":
            total += max(0.0, end - start)
        start = end
    return total / 60


def dynamic(household, model, seed=0, start=date(2023, 1, 2), weather=None):
    """Sample CHECK_DAYS days and check what the model produces. weather: the task's DayWeather list, cycled over the
    sampled days, so uses that depend on outdoor temperature (fans, coolers, heaters) are checked in the planned season's
    weather; without it every temperature condition holds."""
    out, rng = [], np.random.default_rng(seed)
    sampler = Sampler(household, model)
    days = []
    for i in range(CHECK_DAYS):
        w = weather[i % len(weather)] if weather else None
        days.append(sampler.day(start + timedelta(days=i), rng, None if w is None else w.temperature_c,
                                None if w is None else w.daily_mean_c))
    planned, dropped, shifted, planned_on = {}, {}, {}, {}
    for d in days:
        for e in d.events:
            planned[e.activity] = planned.get(e.activity, 0) + 1
            planned_on.setdefault(e.activity, {}).setdefault(d.day, 0)
            planned_on[e.activity][d.day] += 1
        for name, reason in d.dropped:
            dropped.setdefault(name, []).append((d.day, reason))
        for name, gap in d.shifted:
            shifted.setdefault(name, []).append(gap)
    for name, gaps in shifted.items():
        share = len(gaps) / max(1, planned.get(name, 0))
        if share > DROP_SHARE:
            out.append(Violation("D2", f"activity '{name}' was moved outside its window on {share:.0%} of sampled uses "
                                       f"(by up to {max(gaps)} min) because its actor was not at home and awake inside it",
                                 "warning"))
    for name, reasons in dropped.items():
        share = len(reasons) / (len(reasons) + planned.get(name, 0))
        if share > DROP_SHARE:
            lost = {day: sum(1 for d, _ in reasons if d == day) for day in DAYS}
            where = ", ".join(f"{day} {n} of {n + planned_on.get(name, {}).get(day, 0)}" for day, n in lost.items() if n)
            day, reason = reasons[0]
            out.append(Violation("D1", f"activity '{name}' could not happen on {share:.0%} of sampled uses (uses lost by "
                                       f"weekday: {where}), e.g. on {day}: '{reason}'; on those days move its timing to "
                                       "when the actor is at home and awake (check that member's pattern for those days), "
                                       "leave those days out of the activity, or change the actor"))
    for t in targets(household):
        value = measure(t, model, days, household.device_region)
        if not t.hard_low <= value <= t.hard_high and t.period is None:
            out.append(Violation("Q2", f"the survey says: {t.fact}; the sampled days give {value:.1f} {t.unit()}, far "
                                       f"from it (aim for {t.low:.1f}-{t.high:.1f}: change how often or how long it is used; for a while_present "
                                       f"use its window, presence and temperature condition set its hours)"))
        elif not t.low <= value <= t.high:
            out.append(Violation("Q2", f"the survey says: {t.fact}; the sampled days give {value:.1f} {t.unit()} "
                                       f"(target {t.low:.1f}-{t.high:.1f})", "warning"))
    target = household.meta.get("day_adults")
    if target is not None:
        weekdays = [d for d in days if d.day in DAYS[:5]]
        adults = [m.id for m in household.members if m.group == "adult"]
        home = [sum(int((np.isin(d.states[a][DAYTIME[0]:DAYTIME[1]], [HOME, ASLEEP])).sum() >= DAYTIME_MIN) for a in adults)
                for d in weekdays]
        mean = float(np.mean(home)) if home else 0.0
        if abs(mean - target) > DAYTIME_TOLERANCE:
            out.append(Violation("Q1", f"on sampled weekdays {mean:.1f} adults are at home for 5+ hours between 09:00 and 17:00 "
                                       f"on average; the survey says {target} typically are"))
    return out, days


def verify(household, model, seed=0, weather=None):
    """Static then dynamic rules (call correct() first to enforce recorded facts)."""
    errors = static(household, model)
    if any(v.severity == "error" for v in errors):
        return errors
    dyn, _ = dynamic(household, model, seed, weather=weather)
    return errors + dyn
