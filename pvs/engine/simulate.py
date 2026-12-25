"""Device physics: a sampled day -> electricity by end use, per minute, in local clock time.

Every power, standby, cycle energy and annual cold-appliance energy is a device-library value; the home's own survey
gives what it owns, its systems and its size. Constants without a published source are marked ASSUMPTION here or in
water.py / thermal.py. No value is fitted to any population's meter data.
"""
from dataclasses import dataclass, replace

import numpy as np

from pvs import devices as D
from pvs.behaviour.model import effective_household
from pvs.behaviour.sampler import ASLEEP, HOME, owned_counts
from pvs.engine import parts, thermal, water

END_USES = ("wet", "cooking", "electronics", "other", "cold", "standby", "always_on", "lighting", "water_heating",
            "showers", "space_heating", "space_heating_storage", "heating_aux", "cooling")
CATEGORY_END_USE = {"wet": "wet", "cooking": "cooking", "electronics": "electronics", "other": "other",
                    "cooling": "cooling", "heating": "space_heating", "water": "showers"}
DARK_GHI = 60.0                      # W/m2: lights needed below this outdoor irradiance (CREST lighting model mean)
COLD_PERIOD_MIN = 60                 # ASSUMPTION: compressor on/off period of a cold appliance
OCCUPANT_W = {HOME: 100.0, ASLEEP: 70.0}   # ASSUMPTION: sensible heat per person
APPLIANCE_GAIN_SHARE = 0.85          # ASSUMPTION: share of indoor electricity that ends up as room heat
ROOM_C = {"UK": 18.0, "IN": 28.0, "MG": 28.0, "JP": 20.0, "UY": 20.0, "ZA": 20.0}  # ASSUMPTION: room around a hot-water tank (JP, UY: the
                                                                        # IEC 60379 reference room of their loss values)
# hot-water tanks of a region's stock, (litres, loss W/K), instead of the UK cylinder or the 15 L Indian geyser:
# UY 60 L, 1.25 W/K (label-registry median x 1.3 for the 2019-20 stock, the same product whether coded geyser or
# immersion_heater); JP 370 L night-storage tank and heat-pump water heater, 2.0 W/K (ASSUMPTION: no source found);
# ZA geyser 150 L (80% of sales), 2.5 W/K (range 1.9-3.2)
REGION_TANK = {("geyser", "UY"): (60.0, 1.25), ("immersion_heater", "UY"): (60.0, 1.25),
               ("geyser", "ZA"): (150.0, 2.5), ("immersion_heater", "ZA"): (150.0, 2.5),
               ("immersion_heater", "JP"): (370.0, 2.0), ("ecocute", "JP"): (370.0, 2.0)}
ECOCUTE_COP = 3.2                    # heat-pump water heater, annual mean
AC_COP = 3.0                         # ASSUMPTION: fixed-speed room air conditioner
BOILER_HEAT_W = 20000.0              # ASSUMPTION: fuel boiler output, only to decide when its pump and fan run
NIGHT_WINDOW = (23 * 60, 8 * 60)     # Irish and UK night tariff hours (local winter time) for storage heaters
LAMP_KEYS = {"led": "led_lamp", "cfl": "cfl_lamp", "incandescent": "incandescent_lamp", "halogen": "halogen_lamp",
             "tube": "tube_lamp"}
# a Japanese light point is mostly a ceiling fixture (ASSUMPTION): LED points half integral ceiling lights, half bulbs; fluorescent points two thirds ring ceiling
# fixtures, one third straight tubes
LAMP_ROWS = {"JP": {"led": (("ceiling_light_led", 0.5), ("led_lamp", 0.5)),
                    "tube": (("ceiling_light_fluorescent", 2 / 3), ("tube_lamp", 1 / 3))}}


@dataclass
class DayWeather:
    temperature_c: np.ndarray        # 24 hourly values, local clock
    ghi_wm2: np.ndarray              # 24 hourly values, mean over the preceding hour
    daily_mean_c: float
    cold_water_c: float
    humidity_pct: float | None = None   # daily mean relative humidity


def minute_series(hourly, preceding_mean=False):
    """24 hourly values -> 1440 minute values by linear interpolation (periodic)."""
    x = np.arange(24) + (-0.5 if preceding_mean else 0.0)
    return np.interp(np.arange(1440) / 60.0, x, np.asarray(hourly, float), period=24)


def floor_area(household):
    d = household.dwelling
    if d.floor_area_m2:
        return d.floor_area_m2
    if d.rooms:
        return 14.0 * d.rooms                 # ASSUMPTION
    if d.bedrooms:
        return 30.0 + 25.0 * d.bedrooms       # ASSUMPTION
    return 80.0                               # ASSUMPTION


def device(household, key, region):
    """A library device, with the power the household's own survey recorded (nameplate) when there is one."""
    dev = D.get(key, region)
    recorded = (household.meta.get("power_w") or {}).get(key)
    return replace(dev, power_w=float(recorded)) if recorded else dev


def lamp_watts(household, model, region):
    if household.meta.get("lamp_w"):
        return float(household.meta["lamp_w"])            # mean wattage of the home's recorded bulbs
    mix = household.meta.get("lamp_mix") or model.lighting.lamp_mix
    if not mix:
        raise ValueError(f"{household.id}: no lamp mix recorded or planned")
    rows = LAMP_ROWS.get(region, {})
    return sum(share * sum(f * D.get(key, region).power_w for key, f in rows.get(k, ((LAMP_KEYS[k], 1.0),)))
               for k, share in mix.items())


def _span(arr, start, end, value):
    idx = np.arange(start, end) % 1440
    np.add.at(arr, idx, value)


def room_ac(units, setpoint_c, outdoor_c, rated_w, inverter_share, ref_c=None):
    """Part "ac_room": electricity W[1440] of room air conditioners, per running unit. A unit in steady running
    draws rated input x the load line of the outdoor temperature x a set-point factor (fixed speed), or that times
    AC_INVERTER_RATIO (inverter), mixed by the inverter share of the stock; a unit that has just switched on draws full
    rated input (1.2x for an inverter) for AC_PULL_MIN minutes. Constants and sources: pvs/engine/parts.py."""
    if not np.any(units > 0):
        return np.zeros(1440)
    lo, hi = parts.AC_LOAD_LINE_C
    ref = parts.AC_SETPOINT_REF_C if ref_c is None else ref_c
    sp = np.where(np.isnan(setpoint_c), ref, setpoint_c)
    duty = np.clip((outdoor_c - lo) / (hi - lo), 0.0, 1.0) * np.clip(1.0 + parts.AC_SETPOINT_SLOPE * (ref - sp), 0.5, 1.5)
    steady = (1 - inverter_share) * np.minimum(duty, 1.0) + inverter_share * np.minimum(duty * parts.AC_INVERTER_RATIO,
                                                                                       parts.AC_INVERTER_PULL)
    pull_level = (1 - inverter_share) * 1.0 + inverter_share * parts.AC_INVERTER_PULL
    started = np.maximum(0.0, units - np.roll(units, 1))          # units switched on this minute (the day is periodic)
    pulling = np.zeros(1440)
    for t in np.flatnonzero(started):
        pulling[np.arange(t, t + parts.AC_PULL_MIN) % 1440] += started[t]
    pulling = np.minimum(pulling, units)
    return rated_w * ((units - pulling) * steady + pulling * np.maximum(pull_level, steady))


def _recent_starts(units, minutes):
    """Units switched on within the last `minutes` minutes, at most the units running (the day is periodic)."""
    started = np.maximum(0.0, units - np.roll(units, 1))
    recent = np.zeros(1440)
    for t in np.flatnonzero(started):
        recent[np.arange(t, t + minutes) % 1440] += started[t]
    return np.minimum(recent, units)


def room_ac_heat(units, setpoint_c, outdoor_c, rated_cool_w, country, humidity_pct):
    """Part "ac_heat": electricity W[1440] of room air conditioners heating, per running unit (fixed speed and
    inverter mixed by the inverter share of the stock): the heating load line of the outdoor temperature x a set-point
    factor x a humid-cold defrost factor, a pull-up after switch-on, an inverter floor, and only the fan at mild outdoor
    temperatures. Constants and sources: pvs/engine/parts.py."""
    if not np.any(units > 0):
        return np.zeros(1440)
    f = parts
    share = f.AC_INVERTER_SHARE.get(country, 0.0)
    rated = rated_cool_w * f.AC_HEAT_INPUT_RATIO.get(country, f.AC_HEAT_INPUT_RATIO_DEFAULT)
    ref = f.AC_HEAT_SETPOINT_REF_C.get(country, f.AC_HEAT_SETPOINT_DEFAULT_C)
    sp = np.where(np.isnan(setpoint_c), ref, setpoint_c)
    load = np.clip((f.AC_HEAT_ZERO_C - outdoor_c) / (f.AC_HEAT_ZERO_C - f.AC_HEAT_FULL_C), 0.0, 1.0)
    cold_c, humid_pct, defrost = f.AC_HEAT_DEFROST
    humid = humidity_pct is not None and humidity_pct >= humid_pct
    need = load * np.clip(1.0 + f.AC_HEAT_SLOPE * (sp - ref), 0.5, 1.5) * np.where(humid & (outdoor_c < cold_c), defrost, 1.0)
    pull = f.AC_HEAT_PULL.get(country, f.AC_HEAT_PULL_DEFAULT)
    fixed = np.minimum(need, np.where(outdoor_c < 2.0, 0.9, 1.0))
    inverter = np.clip(f.AC_HEAT_INVERTER_FACTOR * need, f.AC_HEAT_INVERTER_FLOOR, pull)
    p_fixed, p_inv = (_recent_starts(units, m) for m in f.AC_HEAT_PULL_MIN)
    watts = rated * ((1 - share) * ((units - p_fixed) * fixed + p_fixed * np.maximum(1.0, fixed))
                     + share * ((units - p_inv) * inverter + p_inv * np.maximum(pull, inverter)))
    return np.where(outdoor_c >= f.AC_HEAT_ZERO_C, units * f.AC_HEAT_FAN_W, watts)


def simulate_day(household, model, day, weather, rng, region=None):
    """Returns {end use: W[1440]} for one sampled day."""
    household = effective_household(household, model)          # systems the planner declared where none were recorded
    region = region or household.device_region
    owned = owned_counts(household, model)
    out = {k: np.zeros(1440) for k in END_USES}
    temp_c = minute_series(weather.temperature_c)
    ghi = np.maximum(0.0, minute_series(weather.ghi_wm2, preceding_mean=True))
    running = {}

    # 1. device uses from the sampled events
    ac_units = {k: np.zeros(1440) for k in D.AC_KEYS}
    ac_setpoint = np.full(1440, np.nan)
    heat_units = {k: np.zeros(1440) for k in D.AC_KEYS}     # air conditioners that heat
    heat_setpoint = np.full(1440, np.nan)
    pumped = np.zeros(1440)
    for e in day.events:
        if e.device in ("shower", "bath", "hot_water"):
            if e.device == "shower" and e.shower_type == "electric":
                _span(out["showers"], e.start, e.end, D.get("electric_shower", region).power_w)
            elif e.device == "shower" and e.shower_type == "pumped":
                _span(pumped, e.start, e.end, D.get("pumped_shower", region).power_w)
            continue
        dev = device(household, e.device, region)
        _span(running.setdefault(e.device, np.zeros(1440)), e.start, e.end, e.units)
        if e.device in D.AC_KEYS:
            idx = np.arange(e.start, e.end) % 1440
            heats = getattr(e, "heating", None)
            if heats is None:
                heats = weather.daily_mean_c < parts.AC_HEAT_DAY_MEAN_C
            if parts.on("ac_heat") and heats:
                _span(heat_units[e.device], e.start, e.end, e.units)
                if e.setpoint_c is not None:
                    heat_setpoint[idx] = np.fmax(heat_setpoint[idx], e.setpoint_c)
                continue
            _span(ac_units[e.device], e.start, e.end, e.units)
            ac_setpoint[idx] = np.fmin(ac_setpoint[idx], e.setpoint_c if e.setpoint_c is not None else 26.0)
            continue
        if dev.mode in ("cycle", "duration"):
            share = 1.0                                   # thermostatic cooking over a session
            if parts.on("cooking_duty") and not e.activity.startswith("crest "):
                share = parts.COOKING_DUTY.get(e.device, 1.0)
            _span(out[CATEGORY_END_USE[dev.category]], e.start, e.end, dev.power_w * e.units * share)
        elif e.device in ("electric_shower", "instant_water_heater"):     # instantaneous water heating used directly
            _span(out["showers"], e.start, e.end, dev.power_w * e.units)
    out["showers"] += pumped

    # 2. standby of owned devices while not running; standing loads; cold appliances
    out["always_on"] += parts.always_on_w(household)
    for key, count in owned.items():
        if key == "light_points" or count <= 0:
            continue
        dev = D.get(key, region)
        if dev.mode == "standby_only":
            out["always_on"] += dev.standby_w * count
        elif dev.mode == "cold":
            mean_w = dev.annual_kwh * 1000.0 / 8760.0
            duty = min(1.0, mean_w / dev.power_w)
            on_min = max(1, int(round(duty * COLD_PERIOD_MIN)))
            for _ in range(count):
                # square wave whose mean is exactly the label energy (on-power rescaled for the rounded on-time)
                phase = int(rng.integers(COLD_PERIOD_MIN))
                wave = ((np.arange(1440) + phase) % COLD_PERIOD_MIN) < on_min
                out["cold"] += wave * mean_w * COLD_PERIOD_MIN / on_min
        elif dev.standby_w > 0 and dev.mode in ("cycle", "duration"):
            idle = np.maximum(0.0, count - running.get(key, 0.0))
            out["standby"] += dev.standby_w * idle

    # 3. lighting: lights on per awake person at home while it is dark
    points = household.light_points or model.lighting.light_points or 0
    awake = sum((s == HOME).astype(float) for s in day.states.values())
    per_person = rng.uniform(*sorted(model.lighting.lights_per_awake_person))
    night = getattr(model.lighting, "night_lights", 0) or 0       # lights left on dusk to dawn
    lit = np.minimum(points, np.round(awake * per_person) + night) * (ghi < DARK_GHI)
    out["lighting"] = lit * lamp_watts(household, model, region)

    # 4. hot water
    draws = np.zeros(1440)
    for minute, litres, what in day.draws:
        if what != "shower:electric":
            draws[int(minute) % 1440] += litres
    water_systems = set(household.systems.water_heating)
    tank_key = next((k for k in D.TANK_KEYS if owned.get(k, 0) > 0), None)
    electric_tank = tank_key is not None
    boiler_water = bool(water_systems & {"boiler", "gas", "oil", "solid_fuel"})
    space = set(household.systems.space_heating)
    boiler_heats_space = bool(space & {"gas_boiler", "oil_boiler", "solid_fuel"})
    heating_on = ~np.isnan(day.heating_setpoint)
    boiler_water_on = day.boiler_water_on | (heating_on if boiler_water and boiler_heats_space else False)
    if electric_tank or boiler_water:
        geyser = tank_key == "geyser"
        cop = ECOCUTE_COP if tank_key == "ecocute" else 1.0           # heat-pump water heater: heat = electricity x COP
        element = D.get(tank_key, region).power_w * cop if electric_tank else 0.0
        jacket = household.meta.get("tank_jacket", True)
        litres, loss = REGION_TANK.get((tank_key, region), (
            water.GEYSER_LITRES if geyser else water.CYLINDER_LITRES,
            water.LOSS_GEYSER_W_PER_K if geyser else (water.LOSS_JACKET_W_PER_K if jacket else water.LOSS_BARE_W_PER_K)))
        if region == "UY" and parts.on("tank_loss_uy"):
            loss = parts.TANK_LOSS_UY_W_PER_K
        tank = water.Tank(litres=litres, setpoint_c=water.SETPOINT_C, element_w=element,
                          boiler_w=water.BOILER_COIL_W if boiler_water else 0.0, loss_w_per_k=loss, room_c=ROOM_C[region])
        elec, fuel, _unmet = water.simulate(tank, day.electric_water_on, boiler_water_on, draws, weather.cold_water_c)
        out["water_heating"] += elec / cop
        water_boiler_firing = fuel > 0
    else:
        water_boiler_firing = np.zeros(1440, bool)
    if "electric_instant" in water_systems and not electric_tank and not boiler_water:
        # instantaneous heater: heat each draw as it happens
        out["water_heating"] += np.minimum(D.get("instant_water_heater", region).power_w,
                                           draws * water.RHO_C * max(0.0, water.USE_C - weather.cold_water_c) / 60.0)

    # 5. space heating and cooling through the thermal zone
    area = floor_area(household)
    zone = thermal.Zone.from_floor_area(area, household.meta.get("fabric", "average"))
    occupants = sum(np.vectorize(OCCUPANT_W.get, otypes=[float])(s, 0.0) for s in day.states.values())
    indoor = sum(v for k, v in out.items() if k not in ("space_heating_storage",))
    # plug-in heaters are plan uses only (already in space_heating); all their heat goes to the room
    plugin_heat = out["space_heating"].copy()
    gains = occupants + APPLIANCE_GAIN_SHARE * (indoor - plugin_heat) + plugin_heat
    # fixed electric heating controlled by the plan's heating periods (fixed heaters, heat pumps); not plug-in heaters
    electric_main = bool(space & {"electric_direct", "heat_pump"}) and not boiler_heats_space
    storage = "electric_storage" in space and not boiler_heats_space
    gas_or_oil = bool(space & {"gas_boiler", "oil_boiler"})
    heat_cap = BOILER_HEAT_W if (electric_main or storage or boiler_heats_space) else 0.0
    setpoint = day.heating_setpoint if heat_cap > 0 else np.full(1440, np.nan)
    ac_rated = {k: device(household, k, region).power_w for k in D.AC_KEYS if ac_units[k].any() or heat_units[k].any()}
    if parts.on("ac_room"):                       # per-unit room air conditioners; the zone only heats
        heat, _, _ = thermal.simulate(zone, temp_c, ghi, gains, setpoint, heat_cap, np.full(1440, np.nan), np.zeros(1440))
        share = parts.AC_INVERTER_SHARE.get(household.country, 0.0)
        ref = parts.AC_COOL_REF_C.get(household.country) if parts.on("ac_cool_ref") else None
        cool = sum((room_ac(ac_units[k], ac_setpoint, temp_c, w, share, ref) for k, w in ac_rated.items()),
                   np.zeros(1440)) * AC_COP
    else:
        cool_cap = sum((ac_units[k] * w for k, w in ac_rated.items()), np.zeros(1440))
        heat, cool, _ = thermal.simulate(zone, temp_c, ghi, gains, setpoint, heat_cap, ac_setpoint, cool_cap * AC_COP)
    if electric_main and not storage:
        out["space_heating"] += heat / (3.0 if "heat_pump" in space else 1.0)
    elif storage:
        night = np.zeros(1440, bool)
        night[NIGHT_WINDOW[0]:] = True
        night[:NIGHT_WINDOW[1]] = True
        out["space_heating_storage"][night] = heat.sum() / night.sum()
    out["cooling"] += cool / AC_COP
    if parts.on("ac_heat"):
        for k, w in ac_rated.items():
            out["space_heating"] += room_ac_heat(heat_units[k], heat_setpoint, temp_c, w, household.country,
                                                 weather.humidity_pct)
    if gas_or_oil or (boiler_water and water_systems & {"gas", "oil", "boiler"}):
        # pump and burner fan of a gas or oil boiler while it supplies space heat or hot water; controller otherwise
        aux = D.get("gas_boiler_aux", region)
        firing = ((heat > 0) & gas_or_oil) | water_boiler_firing
        out["heating_aux"] += np.where(firing, aux.power_w, aux.standby_w)
    return out


def hourly_kwh(minute_watts):
    """{end use: W[1440]} -> {end use: kWh[24]} plus total and total excluding storage charging."""
    hours = {k: v.reshape(24, 60).mean(axis=1) / 1000.0 for k, v in minute_watts.items()}
    hours["total"] = sum(hours[k] for k in END_USES)
    hours["total_excl_storage"] = hours["total"] - hours["space_heating_storage"]
    return hours
