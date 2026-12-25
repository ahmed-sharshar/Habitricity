"""Sample concrete days from a behaviour model.

For each date: every member's day pattern and transition times are drawn inside their windows; activities are drawn by
probability or weekly frequency and placed at a random feasible minute of their window or anchor range (a member's wake,
leave, return or bedtime): the actor at home and awake, a free unit of the device. A use with no feasible minute moves to
the nearest one up to 60 minutes outside its window, or is dropped. Each day is simulated on its own: an event that runs
past midnight wraps to the start of the same day (a periodic day), so daily energy is conserved.
"""
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from pvs import devices as D
from pvs.behaviour.model import DAYS, WATER_USES, minutes
from pvs.engine import parts

AWAY, HOME, ASLEEP = 0, 1, 2
STATE_CODE = {"away": AWAY, "home": HOME, "asleep": ASLEEP}
MIN_SEGMENT = 5                     # minutes between two sampled transitions
ACTOR_COVERAGE = 0.8                # an actor must be at home and awake for this share of a non-timer use
WET = ("washing_machine", "dishwasher", "tumble_dryer", "washer_dryer")
START_ONLY = WET + ("phone_charger", "water_pump", "rice_cooker", "drinking_water_heater", "pool_pump", "security_light")   # the actor only starts it
SLACK_MIN = 60                      # a use may move this far outside its window when nothing inside is feasible
SHOWER_LITRES = (30.0, 50.0)        # mixer shower draw at about 40 C (ASSUMPTION; CREST mean shower volume 25.7 L at the tap)
BATH_LITRES = (60.0, 90.0)          # bath at about 40 C (ASSUMPTION; CREST mean bath volume 73.3 L)


@dataclass
class Event:
    activity: str
    device: str
    start: int                      # minute of the day
    end: int                        # may exceed 1440 (wraps)
    units: int
    actor: str | None
    shower_type: str | None = None
    setpoint_c: float | None = None
    heating: bool | None = None     # air conditioner: True for an "outdoor below" use, False for "outdoor above", else None


def _heating(act):
    """Whether an air-conditioner use heats: True for an "outdoor below" condition alone, False
    for one with "outdoor above", None without a condition (the engine then decides by the day's mean temperature)."""
    c = act.condition
    if c is None or (c.outdoor_above_c is None and c.outdoor_below_c is None):
        return None
    return c.outdoor_above_c is None


@dataclass
class SampledDay:
    date: date
    day: str
    states: dict                    # member -> int8[1440]
    anchors: dict                   # member -> {anchor: minute or None}
    events: list = field(default_factory=list)
    draws: list = field(default_factory=list)            # (minute, litres at 40 C, what)
    heating_setpoint: np.ndarray = None                   # float[1440], nan when heating is off
    electric_water_on: np.ndarray = None                  # bool[1440]
    boiler_water_on: np.ndarray = None                    # bool[1440]
    dropped: list = field(default_factory=list)          # (activity, reason)
    shifted: list = field(default_factory=list)          # (activity, minutes moved outside its window)


def _doing(state, minute):
    """What a member is doing from a minute on, for error messages: 'asleep until 07:30', 'away until 17:45'."""
    names = {AWAY: "away", HOME: "at home and awake", ASLEEP: "asleep"}
    now = state[minute % 1440]
    later = state[(minute + np.arange(1, 1440)) % 1440]
    change = np.nonzero(later != now)[0]
    if not len(change):
        return f"{names[int(now)]} all day"
    end = (minute + 1 + int(change[0])) % 1440
    return f"{names[int(now)]} until {end // 60:02d}:{end % 60:02d}"


def owned_counts(household, model):
    counts = {k: v for k, v in household.devices.items()}
    for k, v in model.ownership.items():
        counts.setdefault(k, v)
    if household.light_points is None and model.lighting.light_points:
        counts["light_points"] = model.lighting.light_points
    return counts


def _uniform(rng, window, min_sd=0.0):
    """A minute drawn uniformly in the window; with min_sd (part "routine_spread"), normal noise tops the spread up
    to at least min_sd minutes (a window already that wide gets none)."""
    a, b = sorted((minutes(window.earliest), minutes(window.latest)))
    x = rng.uniform(a, b)
    extra = (max(0.0, min_sd ** 2 - (b - a) ** 2 / 12.0)) ** 0.5
    return int(round(x + (rng.normal(0.0, extra) if extra > 0 else 0.0)))


def _widen(candidates, min_sd):
    """Candidate start minutes widened symmetrically, round the clock, so that a uniform draw has at least min_sd
    minutes of spread (part "routine_spread")."""
    need = int(round(min_sd * 12 ** 0.5)) - len(candidates)
    if need <= 0:
        return candidates
    lo, hi = need // 2, need - need // 2
    return np.r_[(candidates[0] - np.arange(lo, 0, -1)) % 1440, candidates, (candidates[-1] + np.arange(1, hi + 1)) % 1440]


def _pattern(rng, member, day):
    options = [p for p in member.patterns if day in p.days]
    weights = np.array([p.weight for p in options], dtype=float)
    return options[rng.choice(len(options), p=weights / weights.sum())]


def _timeline(rng, pattern):
    """Transition minutes and the state array of one day."""
    states, start, bounds = np.empty(1440, np.int8), 0, []
    sd = parts.ROUTINE_SD_MIN if parts.on("routine_spread") else 0.0
    for i, segment in enumerate(pattern.timeline):
        end = 1440 if segment.until == "24:00" or i == len(pattern.timeline) - 1 else _uniform(rng, segment.until, sd)
        end = min(1440 - MIN_SEGMENT, max(MIN_SEGMENT, end)) if i < len(pattern.timeline) - 1 else end
        end = min(1440, max(end, start + MIN_SEGMENT)) if i < len(pattern.timeline) - 1 else 1440
        states[start:end] = STATE_CODE[segment.state]
        bounds.append((segment.state, start, end))
        start = end
    return states, bounds


def _bounds(states):
    """State array -> [(state, start, end)] segments."""
    names = {v: k for k, v in STATE_CODE.items()}
    cuts = np.flatnonzero(np.diff(states)) + 1
    starts, ends = np.r_[0, cuts], np.r_[cuts, 1440]
    return [(names[int(states[a])], int(a), int(b)) for a, b in zip(starts, ends)]


def _anchors(bounds):
    awake = [(s, a, b) for s, a, b in bounds]
    wake = next((a for s, a, _ in awake if s != "asleep" and a > 0), None)
    leave = next((a for (s0, _, _), (s, a, _) in zip(awake, awake[1:]) if s0 == "home" and s == "away"), None)
    back = [a for (s0, _, _), (s, a, _) in zip(awake, awake[1:]) if s0 == "away" and s == "home"]
    sleep = [a for (s0, _, _), (s, a, _) in zip(awake, awake[1:]) if s0 != "asleep" and s == "asleep"]
    return {"wake": wake, "leave": leave, "return": back[-1] if back else None, "bedtime": sleep[-1] if sleep else None}


def window_minutes(window):
    """All minutes of a window; a window whose earliest time is after its latest crosses midnight."""
    a, b = minutes(window.earliest) % 1440, minutes(window.latest)
    if b == 1440:
        b = 1439
    return np.arange(a, b + 1) if a <= b else np.r_[np.arange(a, 1440), np.arange(0, b + 1)]


def _window_sum(values, starts, length):
    """Sum of values[t:t+length] (wrapping at midnight) for every start t."""
    doubled = np.concatenate([[0], np.cumsum(np.tile(values, 2))])
    starts = np.asarray(starts)
    return doubled[starts + min(length, 1440)] - doubled[starts]


def _period_mask(rng, periods, day, minute_count=1440):
    mask = np.zeros(minute_count, bool)
    for p in periods:
        if day not in p.days or rng.random() > getattr(p, "probability", 1.0):
            continue
        a, b = _uniform(rng, p.start), _uniform(rng, p.end)
        if b > a:
            mask[a:b] = True
        else:                                            # crosses midnight
            mask[a:] = True
            mask[:b] = True
    return mask


class Sampler:
    def __init__(self, household, model, region=None):
        self.h, self.m = household, model
        self.region = region or household.device_region
        self.owned = owned_counts(household, model)
        self.members = {m.id: m for m in model.members}
        self.adults = [m.id for m in household.members if m.group in ("adult", "unknown") and m.id in self.members] or list(self.members)

    def day(self, when, rng, hourly_temperature=None, daily_mean_c=None, states=None, skip_devices=()):
        """One sampled day. hourly_temperature: 24 local-hour outdoor temperatures (for conditions).

        states: occupancy from elsewhere ({member: int8[1440]}), e.g. a statistical model; the members' patterns are then
        not used. skip_devices: activities of these devices are not placed (another model supplies them)."""
        day = DAYS[when.weekday()]
        anchors = {}
        if states is None:
            states = {}
            for mid, member in self.members.items():
                s, bounds = _timeline(rng, _pattern(rng, member, day))
                states[mid], anchors[mid] = s, _anchors(bounds)
        else:
            anchors = {mid: _anchors(_bounds(s)) for mid, s in states.items()}
        out = SampledDay(date=when, day=day, states=states, anchors=anchors)
        busy = {}                                        # device -> int[1440] units running
        temps = None if hourly_temperature is None else np.repeat(np.asarray(hourly_temperature, float), 60)
        for act in self.m.activities:
            if day not in act.days or act.device in skip_devices:
                continue
            for start, anchored in self._occurrences(act, rng, out, temps):
                self._place(act, start, anchored, rng, out, busy, temps)
        heating_on = daily_mean_c is None or daily_mean_c < self.m.heating.used_when_daily_mean_below_c
        setpoint = np.full(1440, np.nan)
        if heating_on:
            for p in self.m.heating.periods:
                if day in p.days:
                    setpoint[_period_mask(rng, [p], day)] = p.setpoint_c
        out.heating_setpoint = setpoint
        hw = self.m.hot_water
        out.electric_water_on = np.ones(1440, bool) if hw.electric_heater_always_on else _period_mask(rng, hw.electric_heater_periods, day)
        out.boiler_water_on = _period_mask(rng, hw.boiler_periods, day)
        return out

    def _occurrences(self, act, rng, out, temps):
        """Candidate start minutes (and the anchored member) of each of an activity's uses on this day."""
        if act.mode == "while_present":
            if act.probability is not None and rng.random() > act.probability:
                return []
            return [(None, None)]
        if act.per_week is not None:
            mean = rng.uniform(*sorted(act.per_week)) / max(1, len(act.days))
            n = int(mean) + int(rng.random() < mean - int(mean))
        else:
            n = int(rng.random() < (act.probability if act.probability is not None else 1.0))
        uses = []
        for _ in range(n):
            t = act.timing
            sd = parts.ACTIVITY_SD_MIN if parts.on("routine_spread") else 0.0
            if act.device == "shower" and parts.on("shower_spread_uy"):
                sd = max(sd, parts.SHOWER_SD_MIN.get(self.region, 0.0))
            if t.window is not None:
                uses.append((_widen(window_minutes(t.window), sd), None))
                continue
            who = t.anchor_member or (act.actor if act.actor in self.members else None)
            pool = [who] if who else list(self.members)
            pool = [m for m in pool if out.anchors[m][t.anchor] is not None]
            if not pool:
                out.dropped.append((act.name, f"nobody has a '{t.anchor}' on {out.day}"))
                continue
            m = pool[rng.integers(len(pool))]
            lo, hi = sorted(t.offset_min)
            uses.append((_widen((out.anchors[m][t.anchor] + np.arange(lo, hi + 1)) % 1440, sd), m))
        return uses

    def _length(self, act, rng):
        if act.device in WATER_USES:
            lo, hi = act.duration_min or (5, 10)
            return int(rng.integers(lo, hi + 1))
        dev = D.get(act.device, self.region)
        if dev.mode == "cycle":
            return int(round(dev.cycle_min))
        lo, hi = act.duration_min or (int(dev.min_minutes or 10), int(dev.min_minutes or 10))
        return int(rng.integers(min(lo, hi), max(lo, hi) + 1))

    def _pool(self, act, anchored):
        if act.actor in self.members:
            pool = [act.actor]
        elif act.actor == "any_adult":
            pool = [m for m in self.members if m in self.adults]
        else:
            pool = list(self.members)
        return [anchored] if anchored in pool else pool

    def _feasible(self, act, starts, length, out, busy, anchored):
        """[(start, actor)] for the feasible starts among `starts`: a free unit of the device for the whole use, and the
        actor at home and awake for most of it (only at the start for start-only devices). Timer starts need nobody;
        unattended uses (presence 'anyone_home') need someone at home, asleep allowed."""
        ok = np.ones(len(starts), bool)
        water = act.device in WATER_USES
        if not water:
            cap = self.owned.get(act.device, 0)
            run = busy.setdefault(act.device, np.zeros(1440, np.int16))
            ok &= _window_sum((run + act.units > cap).astype(int), starts, length) == 0
        if act.delay_start:
            return [(int(t), None) for t in starts[ok]], ok.any()
        if act.presence == "anyone_home":
            here = np.any([st != AWAY for st in out.states.values()], axis=0)
            return [(int(t), None) for t in starts[ok & here[starts]]], ok.any()
        span = 1 if act.device in START_ONLY else (length if water else min(length, 240))
        need = max(1, int(np.ceil(ACTOR_COVERAGE * span)))
        options = []
        for who in self._pool(act, anchored):
            home = (out.states[who] == HOME).astype(int)
            fit = ok & (home[starts] == 1) & (_window_sum(home, starts, span) >= need)
            options += [(int(t), who) for t in starts[fit]]
        return options, ok.any()

    def _place(self, act, candidates, anchored, rng, out, busy, temps):
        """Place one use at a random feasible start inside its candidate minutes (window or anchor offsets). With none,
        the nearest feasible start up to SLACK_MIN minutes outside them is used (people shift a routine a little, e.g.
        a late riser showers later); with none there either, the use is dropped. A use whose weather condition does
        not hold anywhere in its window simply does not happen."""
        if act.mode == "while_present":
            self._place_presence(act, rng, out, busy, temps)
            return
        candidates = np.asarray(candidates) % 1440                   # in time order, a window may cross midnight
        weather_ok = self._condition(act, temps)
        candidates = candidates[weather_ok[candidates]]
        if not len(candidates):
            return
        length = self._length(act, rng)
        options, free = self._feasible(act, candidates, length, out, busy, anchored)
        if not options:
            steps = np.arange(1, SLACK_MIN + 1)
            near = np.r_[(candidates[0] - steps) % 1440, (candidates[-1] + steps) % 1440]
            distance = np.r_[steps, steps]
            keep = weather_ok[near] & ~np.isin(near, candidates)
            near, distance = near[keep], distance[keep]
            shifted, free_near = self._feasible(act, near, length, out, busy, anchored)
            if shifted:
                gap = {int(t): int(d) for t, d in zip(near, distance)}
                best = min(gap[t] for t, _ in shifted)
                options = [(t, w) for t, w in shifted if gap[t] == best]
                out.shifted.append((act.name, best))
            else:
                a, b = int(candidates[0]), int(candidates[-1])
                when = f"between {a // 60:02d}:{a % 60:02d} and {b // 60:02d}:{b % 60:02d} (or within {SLACK_MIN} min)"
                doing = "; ".join(f"{who} {_doing(out.states[who], a)}" for who in self._pool(act, anchored)[:4])
                reason = (f"more {act.device} running at once than the {self.owned.get(act.device, 0)} owned {when}"
                          if not (free or free_near) else
                          f"nobody at home {when} ({doing})" if act.presence == "anyone_home" and not act.delay_start else
                          f"no {act.actor} at home and awake {when} ({doing})")
                out.dropped.append((act.name, reason))
                return
        start, who = options[rng.integers(len(options))]
        if act.device in WATER_USES:
            litres = act.litres or (SHOWER_LITRES if act.device == "shower" else BATH_LITRES if act.device == "bath" else (5.0, 10.0))
            out.events.append(Event(act.name, act.device, start, start + length, 1, who, act.shower_type))
            out.draws.append((start, float(rng.uniform(*sorted(litres))), act.device if act.device != "shower" else f"shower:{act.shower_type or 'mixer'}"))
            return
        busy[act.device][np.arange(start, start + length) % 1440] += act.units
        out.events.append(Event(act.name, act.device, start, start + length, act.units, who, setpoint_c=act.setpoint_c,
                                heating=_heating(act)))

    @staticmethod
    def _condition(act, temps):
        """bool[1440]: minutes at which the activity's outdoor-temperature condition holds."""
        ok = np.ones(1440, bool)
        if act.condition is not None and temps is not None:
            if act.condition.outdoor_above_c is not None:
                ok &= temps > act.condition.outdoor_above_c
            if act.condition.outdoor_below_c is not None:
                ok &= temps < act.condition.outdoor_below_c
        return ok

    def _place_presence(self, act, rng, out, busy, temps):
        """A device on whenever its people are present inside the timing window (and the condition holds)."""
        if act.presence == "actor_home" and act.actor in self.members:
            present = out.states[act.actor] != AWAY
        elif act.presence == "actor_asleep" and act.actor in self.members:   # a unit used for sleep
            present = out.states[act.actor] == ASLEEP
        else:
            wanted = [HOME, ASLEEP] if act.presence == "anyone_home" else [HOME]
            present = np.any([np.isin(s, wanted) for s in out.states.values()], axis=0)
        window = np.ones(1440, bool)
        if act.timing.window is not None:
            a, b = minutes(act.timing.window.earliest), minutes(act.timing.window.latest)
            if parts.on("window_spread"):              # switch-on and switch-off move from day to day
                a, b = _spread_window(a, b, parts.ACTIVITY_SD_MIN, rng)
            window = np.zeros(1440, bool)
            if b > a:
                window[a:b] = True
            else:
                window[a:] = True
                window[:b] = True
        on = present & window
        if act.condition is not None and temps is not None:
            c = act.condition
            ok = np.ones(1440, bool)
            if c.outdoor_above_c is not None:
                ok &= temps > c.outdoor_above_c
            if c.outdoor_below_c is not None:
                ok &= temps < c.outdoor_below_c
            if parts.on("condition"):                   # asleep, nobody switches the device off (pvs/engine/parts.py)
                if act.presence in ("actor_home", "actor_asleep") and act.actor in self.members:
                    asleep = out.states[act.actor] == ASLEEP
                else:
                    states = list(out.states.values())
                    asleep = np.any([st == ASLEEP for st in states], axis=0) & ~np.any([st == HOME for st in states], axis=0)
                on = _hold_asleep(on, ok, asleep)
            else:
                on &= ok
        cap = self.owned.get(act.device, 0)
        run = busy.setdefault(act.device, np.zeros(1440, np.int16))
        units = np.where(on, np.minimum(act.units, np.maximum(0, cap - run)), 0)
        run += units.astype(np.int16)
        # contiguous runs become events so the engine treats them like any other use
        edges = np.flatnonzero(np.diff(np.concatenate([[0], (units > 0).astype(int), [0]])))
        for a, b in zip(edges[::2], edges[1::2]):
            out.events.append(Event(act.name, act.device, int(a), int(b), int(units[a]), act.actor if act.actor in self.members else None,
                                    setpoint_c=act.setpoint_c, heating=_heating(act)))



def _spread_window(a, b, sd, rng):
    """Window edges (minutes; b may be 1440; a window with b <= a crosses midnight) moved independently by N(0, sd),
    keeping at least 30 minutes of window; a whole-day window has no edges and stays as it is."""
    length = b - a if b > a else b - a + 1440
    if sd <= 0 or length >= 1440:
        return a, b
    da, db = rng.normal(0.0, sd, 2)
    new = int(round(length + db - da))
    if new < 30 or new >= 1440:
        return a, b
    start = int(round(a + da)) % 1440
    return start, (start + new - 1) % 1440 + 1                     # end in 1..1440, so b > a unless it crosses midnight


def _hold_asleep(on, ok, asleep):
    """bool[1440]: inside each stretch of `on` (taken round the clock, so 22:00-07:00 is one stretch) the device follows
    the temperature condition `ok` while someone present is awake, and keeps its state while everyone present is asleep:
    a fan switched on at bedtime because it was hot runs until someone wakes (part "condition")."""
    k = 0 if on.all() else int(np.flatnonzero(~on)[0])          # start the day at a minute outside every stretch
    r_on, r_ok, r_sleep = np.roll(on, -k), np.roll(ok, -k), np.roll(asleep, -k)
    out, state = np.zeros(1440, bool), False
    for m in range(1440):
        if not r_on[m]:
            state = False
        elif not (r_sleep[m] and m > 0 and r_on[m - 1]):          # awake, or the stretch starts: decide by the condition
            state = bool(r_ok[m])
        out[m] = state
    return np.roll(out, k)
