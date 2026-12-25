"""The mean simulated day of a task: the load profile that is scored against the meter.

Every method simulates the same dates of a task with the same weather. The profile is the mean over these dates, and
for each date over parts.days_per_date() sampled days, of the home's electricity without the charging of storage
heaters. The measured days are not adjusted for it.
"""
import zlib
from datetime import date

import numpy as np

from pvs.baselines import crest, fixed, survey
from pvs.behaviour.sampler import Sampler
from pvs.data import assumed
from pvs.engine import parts, simulate as S
from pvs.evaluation import tasks as T

TARGET = "total_excl_storage"
DATES_PER_TASK = 3
STREAM = {"crest": "crest_own"}         # name of a method's random stream, where it differs from the method's name


def dates_of(task, n=DATES_PER_TASK):
    """n of the task's 15 simulated dates, evenly spaced in date order."""
    days = sorted(date.fromisoformat(d) for d in task["sim_dates"])
    return [days[i] for i in np.linspace(0, len(days) - 1, n).round().astype(int)]


def _sampled(household, model, weather, rng):
    sampler = Sampler(household, model)
    return model, [sampler.day(d, rng, w.temperature_c, w.daily_mean_c) for d, w in sorted(weather.items())]


def _crest(household, weather, rng):
    """CREST as published: the appliances the survey recorded, and CREST's own ownership proportions for the others, drawn
    again for every sampled home. Devices that CREST does not know (fans, coolers, air conditioners) follow the fixed
    timetable."""
    drawn = crest.own_devices(household, min(weather).year, rng)
    model = crest.Crest(household.model_copy(update={"devices": {**drawn, **household.devices}}))
    days = [model.day(d, rng, w.temperature_c, w.daily_mean_c) for d, w in sorted(weather.items())]
    extra = {k: v for k, v in drawn.items() if v > 0 and k not in household.devices}
    return model.model.model_copy(update={"ownership": {**model.model.ownership, **extra}}), days


def mean_day(household, method, task, days, model=None):
    """24 hourly kWh. method: "ours" (with a behaviour model), "survey", "fixed" or "crest"."""
    # The two rule-based methods cannot infer ownership, so where the survey records no appliance they get the typical
    # inventory of the place. The planner and CREST decide ownership themselves.
    household = assumed.complete(household, devices=method in ("survey", "fixed"))
    weather = T.weather_for(household, days)
    rng = np.random.default_rng(zlib.crc32(f"compare|{STREAM.get(method, method)}|{task['task_id']}".encode()))
    hours = []
    for _ in range(parts.days_per_date()):
        if method == "crest":
            used, sampled = _crest(household, weather, rng)
        else:
            rules = {"survey": survey, "fixed": fixed}
            used, sampled = _sampled(household, model if method == "ours" else rules[method].model(household), weather, rng)
        hours += [S.hourly_kwh(S.simulate_day(household, used, d, weather[d.date], rng))[TARGET] for d in sampled]
    return np.mean(hours, axis=0)
