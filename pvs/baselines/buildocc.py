"""BuildOcc as published: ATUS-grounded LLM occupant agents (Jung, W. 2026, "BuildOcc: A large language model occupant
agent platform for building energy research", SoftwareX 103068, https://doi.org/10.1016/j.softx.2026.103068;
arXiv:2609.02729; code https://github.com/humanbuildingsynergy/BuildOcc, commit 0db5686, 2026-09-25, package buildocc
1.0.1).

What BuildOcc does (unchanged): one agent per home, a persona sampled from one of four US ATUS strata (O1 employed
single 25-44, O2 retired couple 65+, O3 employed parent with children 35-54, O4 unemployed 25-44); every 15 minutes an
ATUS activity is drawn from the stratum's time-at-activity distribution, and the LLM, given persona, memory stream (Park
et al. retrieval and reflection), indoor and outdoor temperature, tariff and device states, returns one action:
do_nothing, toggle_device, adjust_thermostat or move_room. BuildOcc models no physics and no energy: "zone temperature
and energy accounting are the responsibility of the calling platform" (EnergyPlus in the paper).

Our platform (the host) gives it the same facts and engine the other methods get, nothing from any meter:
- devices the agent controls: the household's appliances (survey, else the typical inventory of pvs/data/assumed.py, as
  for RAMP) with our library ratings; tv, washing_machine and dishwasher use BuildOcc's own
  ids (tv, washer, dishwasher) so its ATUS device hints apply; BuildOcc's three lighting zones (living, bedroom,
  kitchen) each hold a third of the home's light points at its lamp wattage; "hvac" stands for the home's air
  conditioners, if any, starting on with a 22 C set point (as published). The persona's "You own" list is set to these
  devices (BuildOcc's persona extension point) so the agent knows its home;
- zone temperature: the set point while hvac runs, else 0.5 x outdoor + 0.5 x 21 C (ASSUMPTION; no zone model here);
  flat tariff 0.10 $/kWh (below BuildOcc's 0.15 peak threshold; our homes have flat tariffs); local ERA5 outdoor
  temperature of the simulated date;
- energy: the agent's device on-intervals become engine events (air conditioners with the agent's set point); its
  lighting zones are counted directly (on-time x watts); what BuildOcc does not model (showers, water-heater timers,
  heating periods of central systems, cold appliances, standby, base load) follows the fixed-timetable rules placed on
  the agent's occupancy, as for CREST; occupancy: away when the ATUS activity is
  away, asleep while sleeping, else at home, for every member (one agent per home, as published).
Three steps: scripts/run_buildocc.py export, then scripts/buildocc_agents.py in BuildOcc's own environment, then
scripts/run_buildocc.py profiles.
"""
import json
import zlib
from datetime import date

import numpy as np

from pvs import devices as D
from pvs.baselines import fixed
from pvs.behaviour.sampler import ASLEEP, AWAY, HOME, Event, Sampler
from pvs.data import assumed
from pvs.engine import parts, simulate as S
from pvs.evaluation import tasks as T
from pvs.paths import OUTPUTS

WORK = OUTPUTS / "buildocc"
TARGET = "total_excl_storage"
BUILDOCC_ID = {"tv": "tv", "washing_machine": "washer", "dishwasher": "dishwasher"}
ZONES = ("lighting_living", "lighting_bedroom", "lighting_kitchen")
SETPOINT_C, TOU_RATE = 22.0, 0.10


def stratum(household):
    """The nearest of BuildOcc's four ATUS strata, by composition and employment (mechanical rule)."""
    members = household.members
    if any(m.group == "child" for m in members):
        return "O3"
    adults = [m for m in members if m.group != "child"]
    ages = [m.age for m in adults if getattr(m, "age", None)]
    job = household.meta.get("employment_chief_earner")
    if job == "retired" or (ages and min(ages) >= 65):
        return "O2"
    if job in ("unemployed", "carer") and len(adults) <= 1:
        return "O4"
    return "O1"


def host(household):
    """Controllable devices {id: (engine key or None, units, rated W)}, light points and lamp watts, AC key and units."""
    h = assumed.complete(household, devices=True)
    region = h.device_region
    model = fixed.model(h)
    devices, ac = {}, None
    for key, units in h.devices.items():
        if not units or key == "light_points":
            continue
        try:
            dev = D.get(key, region)
        except KeyError:
            continue
        if key in D.AC_KEYS:
            ac = (key, int(units), float(dev.power_w))
            continue
        if dev.mode in ("cycle", "duration") and key not in ("pumped_shower",):     # shower pumps run with the showers
            devices[BUILDOCC_ID.get(key, key)] = (key, int(units), float(dev.power_w) * int(units))
    if ac:
        devices["hvac"] = (ac[0], ac[1], ac[2] * ac[1])
    points = h.light_points or model.lighting.light_points or 0
    lamp_w = S.lamp_watts(h, model, region)
    for z in ZONES:
        devices[z] = (None, 0, round(points / 3 * lamp_w, 1))
    return h, model, devices, points, lamp_w


def export(dataset, tasks, households, dates_of):
    """Write one host configuration per home (stratum, devices, dates with 15-min outdoor temperatures)."""
    out = WORK / "configs" / dataset
    out.mkdir(parents=True, exist_ok=True)
    by_home = {}
    for t in tasks:
        by_home.setdefault(t["home"], set()).update(d.isoformat() for d in dates_of(t))
    for home, dates in by_home.items():
        h, _, devices, _, _ = host(households[home])
        days = sorted(date.fromisoformat(d) for d in dates)
        weather = T.weather_for(h, days)
        cfg = {"home": home, "dataset": dataset, "stratum": stratum(h), "seed": zlib.crc32(home.encode()) % 2**31,
               "devices": [{"id": i, "power_w": round(w, 1), "on": i == "hvac"} for i, (_, _, w) in devices.items()],
               "setpoint_c": SETPOINT_C, "tou_rate": TOU_RATE,
               "dates": [{"date": d.isoformat(),
                          "outdoor_c": np.round(np.interp(np.arange(96) / 4, np.arange(24), weather[d].temperature_c), 1).tolist()}
                         for d in days]}
        (out / f"{home.replace(':', '_')}.json").write_text(json.dumps(cfg))
    return len(by_home)


def load_log(dataset, home):
    path = WORK / "logs" / dataset / f"{home.replace(':', '_')}.json"
    return json.loads(path.read_text()) if path.exists() else None


def _intervals(on):
    """[(start step, end step)] of consecutive True steps."""
    out, start = [], None
    for i, v in enumerate(list(on) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start, i))
            start = None
    return out


def day(household, model, devices, points, lamp_w, when, steps, rng, weather):
    """The engine day of one BuildOcc date, and the agent's lighting (W per minute)."""
    occ = np.array([AWAY if s["occ"] == "away" else ASLEEP if s["category"] == "sleeping" else HOME for s in steps], np.int8)
    states = {m.id: np.repeat(occ, 15) for m in model.members}
    covered = {key for key, _, _ in devices.values() if key}
    sampled = Sampler(household, model).day(when, rng, weather.temperature_c, weather.daily_mean_c, states=states,
                                             skip_devices=covered)
    lighting = np.zeros(1440)
    for dev_id, (key, units, watts) in devices.items():
        on = [dev_id in s["on"] for s in steps]
        for a, b in _intervals(on):
            if dev_id in ZONES:
                lighting[a * 15:b * 15] += watts
            elif dev_id == "hvac":
                for i in range(a, b):                      # the agent's set point of each step
                    sampled.events.append(Event("buildocc hvac", key, i * 15, i * 15 + 15, units, None,
                                                setpoint_c=float(steps[i].get("setpoint_c") or SETPOINT_C)))
            else:
                sampled.events.append(Event(f"buildocc {dev_id}", key, a * 15, b * 15, units, None))
    return sampled, lighting


def predict(household, task, days, log):
    """Expected hourly kWh: per date, the agent's logged day through the engine, parts.days_per_date() draws of the rules
    BuildOcc does not model; mean over the task's dates."""
    h, model, devices, points, lamp_w = host(household)
    model = model.model_copy(deep=True)
    model.lighting.lights_per_awake_person = (0.0, 0.0)     # lighting comes from the agent's zones
    weather = T.weather_for(h, days)
    rng = np.random.default_rng(zlib.crc32(f"buildocc|{task['task_id']}".encode()))
    hours = []
    for d in days:
        steps = log["dates"][d.isoformat()]["steps"]
        for _ in range(parts.days_per_date()):
            sampled, lighting = day(h, model, devices, points, lamp_w, d, steps, rng, weather[d])
            kwh = S.hourly_kwh(S.simulate_day(h, model, sampled, weather[d], rng))[TARGET]
            hours.append(kwh + lighting.reshape(24, 60).sum(axis=1) / 60000.0)
    return np.mean(hours, axis=0)
