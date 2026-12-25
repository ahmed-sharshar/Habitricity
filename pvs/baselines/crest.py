"""CREST: occupancy and appliance activity from the CREST Demand Model v2.3.3 (Loughborough; UK Time Use Survey 2000).

Re-implemented from the workbook's tables and cell formulas (data/raw/crest/CREST_Demand_Model_v2.3.3.xlsm):
- occupancy: combined-state Markov chain per 10 minutes, state "XY" = X residents at home, Y awake; active occupants
  = min(X, Y); sheets tpm<n>_wd / tpm<n>_we, "Starting states", "24hr occupancy" (with probability equal to the uplift
  factor a day keeps someone at home throughout); n residents 1-6 (larger homes use the 6-resident chain and repeat
  occupancy patterns for the extra members);
- appliances: per minute, switch-on probability = calibration scalar x activity probability (ActivityStats, by day type,
  ten-minute period and number of active occupants, capped at 5, the largest count tabulated); the calibration scalar is
  recomputed with the workbook's formula chain (sheet AppliancesAndWaterFixtures, columns H-AD) from the region's
  appliance database (UK 'Any year' or India 2016); a cycle pauses while nobody is active except LEVEL and laundry
  appliances; TV cycle length 70 (-ln(1-U))^1.1 minutes, others the mean cycle length; restart delay after a cycle;
- water fixtures (shower, bath, basin, sink): the same switch-on rule with per-day targets; volumes drawn from the
  WaterUsage sheet.

Everything CREST does not model comes from the fixed-timetable rules (pvs/baselines/fixed.py): ownership of unrecorded
devices, lighting, heating and hot-water controls, and devices CREST lacks (fans, coolers, air conditioners, mixer
grinders, plug-in heaters), placed on CREST's occupancy. So CREST and the fixed timetable differ only in occupancy and activities.
"""
import json
import math
import warnings

import numpy as np
import openpyxl
from openpyxl.utils import column_index_from_string as COL

from pvs.baselines import fixed
from pvs.behaviour.sampler import ASLEEP, AWAY, HOME, Event, Sampler, owned_counts
from pvs.paths import PROCESSED, RAW, save

WORKBOOK = RAW / "crest" / "CREST_Demand_Model_v2.3.3.xlsm"
CACHE = PROCESSED / "crest" / "params.json"
MINUTES_PER_YEAR = 525600
# engine device key -> CREST short name(s); several units use TV1, TV2, TV3
CREST_OF = {"tv": ["TV1", "TV2", "TV3"], "desktop_pc": ["PC"], "printer": ["PRINTER"], "hifi": ["HIFI"],
            "cd_player": ["CD_PLAYER"], "dvd_player": ["VCR_DVD"], "set_top_box": ["RECEIVER"], "iron": ["IRON"],
            "vacuum": ["VACUUM"], "electric_hob": ["HOB"], "hotplate": ["HOB"], "electric_oven": ["OVEN"], "microwave": ["MICROWAVE"],
            "kettle": ["KETTLE"], "toaster": ["SMALL_COOKING"], "dishwasher": ["DISH_WASHER"],
            "tumble_dryer": ["TUMBLE_DRYER"], "washing_machine": ["WASHING_MACHINE"], "washer_dryer": ["WASHER_DRYER"],
            "electric_shower": ["ELEC_SHOWER"]}
# HES devices CREST lacks, given CREST's rule for the closest CREST appliance: (profile, cycle min, annual kWh, HES source)
HES_LIKE = {"laptop": ("ACTIVE_OCC", 300, 29.0, 32.3, 0.112), "games_console": ("ACT_TV", 73, 47.6, 42.3, 0.606)}
NO_PAUSE = ("LEVEL", "ACT_LAUNDRY")
REGION_COLUMNS = {"UK": ("BD", "BL", "AV"), "IN": ("BG", "BO", "AY")}
# CREST has no off-grid database: mini-grid homes take the India 2016 switch-on calibration (device power still comes
# from the engine library's MG rows)
CREST_DATABASE = {"UK": "UK", "IN": "IN", "MG": "IN", "JP": "UK", "UY": "UK", "ZA": "UK"}
# DECISION: CREST as published has a UK and an India database only; Tokyo (2017-18) and Uruguay (2019-20) homes take
# the UK one for switch-on calibration and ownership: their appliance stock (fridge, washing machine and TV in nearly
# every home) is far nearer the UK's than India's. South
# Africa 2004-14: fridge 81%, stove 91%, TV 88% of electrified homes in 2011, also UK


def _state_label(v):
    return f"{int(v):02d}" if isinstance(v, (int, float)) else str(v).strip().zfill(2)


def build_params(workbook=WORKBOOK):
    warnings.filterwarnings("ignore")
    wb = openpyxl.load_workbook(workbook, read_only=True, data_only=True)
    p = {"tpm": {}, "start": {}, "uplift": {}, "activity": {}, "appliances": {}, "fixtures": {}}
    starts = list(wb["Starting states"].iter_rows(min_row=1, max_row=120, max_col=8, values_only=True))
    blocks = [i for i, r in enumerate(starts) if r[0] and str(r[0]).startswith(("Weekday", "Weekend"))]
    for n in range(1, 7):
        for kind, sheet in (("wd", f"tpm{n}_wd"), ("we", f"tpm{n}_we")):
            rows = list(wb[sheet].iter_rows(min_row=10, values_only=True))
            labels = [_state_label(v) for v in rows[0][2:] if v is not None]
            size = len(labels)
            matrix = np.zeros((144, size, size))
            for r in rows[1:]:
                if r[0] is None or not isinstance(r[0], (int, float)):
                    continue
                matrix[int(r[0]) - 1, labels.index(_state_label(r[1]))] = [float(x or 0) for x in r[2:2 + size]]
            p["tpm"][f"{n}|{kind}"] = {"labels": labels, "matrix": matrix.round(6).tolist()}
    for b, kind in zip(blocks, ("wd", "we")):
        table = {}
        for r in starts[b + 3: b + 3 + 49]:
            if r[0] is None:
                break
            table[_state_label(r[0])] = [float(x or 0) for x in r[1:7]]
        for n in range(1, 7):
            labels = p["tpm"][f"{n}|{kind}"]["labels"]
            p["start"][f"{n}|{kind}"] = [table.get(lab, [0] * 6)[n - 1] for lab in labels]
    for r in wb["24hr occupancy"].iter_rows(min_row=4, max_row=9, values_only=True):
        p["uplift"][f"{int(r[0])}|wd"], p["uplift"][f"{int(r[0])}|we"] = float(r[5]), float(r[6])
    stats = list(wb["ActivityStats"].iter_rows(min_row=1, max_row=101, max_col=148, values_only=True))
    averages = {r[2].upper(): float(r[3]) for r in stats[3:10]}
    p["prob_active"] = averages["ACTIVE_OCC"]
    for r in stats[29:101]:
        p["activity"][f"{'we' if r[1] else 'wd'}|{int(r[2])}|{r[3].upper()}"] = [float(x or 0) for x in r[4:148]]
    table = list(wb["AppliancesAndWaterFixtures"].iter_rows(min_row=9, max_row=49, values_only=True))
    c = lambda row, letter: row[COL(letter) - 1]  # noqa: E731
    check = []
    for r in table:
        short, profile = c(r, "E"), c(r, "G")
        if short is None or profile is None or short == "Short name":
            continue
        profile = profile.upper()
        if profile == "ACT_WASHDRES":                         # the appliance sheet's spelling of ActivityStats' Act_WashDress
            profile = "ACT_WASHDRESS"
        is_fixture = short in ("BASIN", "SINK", "SHOWER", "BATH")
        h = 1.0 if profile == "LEVEL" else averages[profile]
        entry = {"profile": profile, "cycle_min": float(c(r, "R")), "restart_min": float(c(r, "S") or 0)}
        if is_fixture:
            entry["ad"] = _calibration(h, p["prob_active"], float(c(r, "P")), 0.0, float(c(r, "V")), entry["cycle_min"],
                                       entry["restart_min"], 1440, profile, volume_units=True)
            check.append((short, entry["ad"], float(c(r, "AD"))))
            p["fixtures"][short] = entry
            continue
        # check the formula chain against the workbook's cached values (computed for its selected database)
        cached = _calibration(h, p["prob_active"], float(c(r, "P")), float(c(r, "T") or 0), float(c(r, "V")),
                              entry["cycle_min"], entry["restart_min"], MINUTES_PER_YEAR, profile)
        check.append((short, cached, float(c(r, "AD"))))
        entry["regions"] = {}
        for region, (pw, sb, an) in REGION_COLUMNS.items():
            power, standby, annual = float(c(r, pw) or 0), float(c(r, sb) or 0), float(c(r, an) or 0)
            entry["regions"][region] = {"ad": _calibration(h, p["prob_active"], power, standby, annual, entry["cycle_min"],
                                                           entry["restart_min"], MINUTES_PER_YEAR, profile)}
        p["appliances"][short] = entry
    for key, (profile, cycle, annual, power, standby) in HES_LIKE.items():
        h = averages[profile] if profile != "ACTIVE_OCC" else averages["ACTIVE_OCC"]
        ad = _calibration(h, p["prob_active"], power, standby, annual, cycle, 0, MINUTES_PER_YEAR, profile)
        p["appliances"][key.upper()] = {"profile": profile, "cycle_min": cycle, "restart_min": 0,
                                        "regions": {"UK": {"ad": ad}, "IN": {"ad": ad}}}
    # WaterUsage: column B = event volume k (litres, 0-150), columns D-F = probability of k for tap, shower, bath
    volumes = list(wb["WaterUsage"].iter_rows(min_row=7, max_row=157, max_col=6, values_only=True))
    p["volumes"] = {name: [float(r[i] or 0) for r in volumes if r[1] is not None] for name, i in (("tap", 3), ("shower", 4), ("bath", 5))}
    p["check"] = [{"short": s, "recomputed_ad": a, "workbook_ad": b} for s, a, b in check]
    save(CACHE, json.dumps(p))
    return p


def _calibration(h, prob_active, power, standby, annual, cycle, restart, minutes, profile, volume_units=False):
    """Workbook columns H-AD: probability of a switch-on event per minute, given the activity occurs."""
    m = 1.0 if profile == "LEVEL" else prob_active
    n = m * minutes
    o = h / m
    u = standby * minutes / (1 if volume_units else 60 * 1000)
    w = annual - u
    if w <= 0 or power - standby <= 0 or cycle <= 0:
        return 0.0
    x = w / ((power - standby) * cycle) * (1 if volume_units else 60 * 1000)
    aa = n - x * cycle - x * restart
    ab = aa * o
    return x / ab if ab > 0 else 0.0


# CREST as published fills a home's appliances from its own ownership proportions (sheet AppliancesAndWaterFixtures,
# "Proportion of dwellings with appliance": UK 'Any year' column AH; India urban 2006-2031 AI-AN, rural AO-AT) where
# nothing tells it what the home owns. Engine key of each CREST appliance, and the engine keys whose survey answer
# settles it (a survey answer, even 0, always wins).
OWN_CACHE = PROCESSED / "crest" / "ownership.json"
OWN_KEY = {"CHEST_FREEZER": "freezer_chest", "FRIDGE_FREEZER": "fridge_freezer", "FRIDGE": "fridge",
           "UPRIGHT_FREEZER": "freezer_upright", "ANSWER_MACHINE": "answer_machine", "CD_PLAYER": "cd_player",
           "CLOCK": "clock", "PHONE": "cordless_phone", "HIFI": "hifi", "IRON": "iron", "VACUUM": "vacuum", "FAX": "fax",
           "PC": "desktop_pc", "PRINTER": "printer", "TV1": "tv", "TV2": "tv", "TV3": "tv", "VCR_DVD": "dvd_player",
           "RECEIVER": "set_top_box", "HOB": "electric_hob", "OVEN": "electric_oven", "MICROWAVE": "microwave",
           "KETTLE": "kettle", "SMALL_COOKING": "toaster", "DISH_WASHER": "dishwasher", "TUMBLE_DRYER": "tumble_dryer",
           "WASHING_MACHINE": "washing_machine", "WASHER_DRYER": "washer_dryer", "ELEC_SHOWER": "electric_shower"}
OWN_SETTLED_BY = {"fridge": {"fridge", "fridge_freezer"}, "fridge_freezer": {"fridge", "fridge_freezer"},
                  "freezer_chest": {"freezer_chest", "freezer_upright"}, "freezer_upright": {"freezer_chest", "freezer_upright"},
                  "electric_hob": {"electric_hob", "induction_cooker", "hotplate"},
                  "washing_machine": {"washing_machine", "washer_dryer"}, "washer_dryer": {"washing_machine", "washer_dryer"}}
OWN_YEARS = (2006, 2011, 2016, 2021, 2026, 2031)


def load_ownership(workbook=WORKBOOK):
    if OWN_CACHE.exists():
        return json.loads(OWN_CACHE.read_text())
    warnings.filterwarnings("ignore")
    wb = openpyxl.load_workbook(workbook, read_only=True, data_only=True)
    c = lambda row, letter: float(row[COL(letter) - 1] or 0)  # noqa: E731
    own = {}
    for r in wb["AppliancesAndWaterFixtures"].iter_rows(min_row=9, max_row=40, values_only=True):
        short = r[COL("E") - 1]
        if short in OWN_KEY:
            own[short] = {"UK": c(r, "AH"), "IN_urban": [c(r, x) for x in ("AI", "AJ", "AK", "AL", "AM", "AN")],
                          "IN_rural": [c(r, x) for x in ("AO", "AP", "AQ", "AR", "AS", "AT")]}
    save(OWN_CACHE, json.dumps(own, indent=1))
    return own


def own_devices(household, year, rng, own=None):
    """CREST's own draw of the appliances the survey has no answer for: each CREST appliance whose engine key (or a key
    that settles it) is not in household.devices is owned with CREST's proportion for the home's database: UK for UK,
    JP and UY device regions (CREST_DATABASE); India urban or rural (mini-grid homes and homes recorded as rural: rural) at the simulated year,
    interpolated between CREST's five-year columns. Returns counts, 0 for an appliance drawn as absent."""
    own = own or load_ownership()
    asked = set(household.devices)
    rural = household.device_region == "MG" or household.meta.get("area_type") == "rural"
    out = {}
    for short, p in own.items():
        key = OWN_KEY[short]
        if asked & OWN_SETTLED_BY.get(key, {key}):
            continue
        share = (p["UK"] if CREST_DATABASE[household.device_region] == "UK"
                 else float(np.interp(year, OWN_YEARS, p["IN_rural" if rural else "IN_urban"])))
        out[key] = out.get(key, 0) + int(rng.random() < share)
    return out


def load_params():
    if not CACHE.exists():
        return build_params()
    return json.loads(CACHE.read_text())


class Crest:
    def __init__(self, household, params=None, region=None):
        self.h = household
        self.p = params or load_params()
        self.region = region or household.device_region
        self.model = fixed.model(household)                 # non-CREST choices: inventory, lighting, controls
        self.owned = owned_counts(household, self.model)
        self.n = max(1, min(6, household.n_people or len(household.members) or 1))
        self.units = []                                      # (engine key, CREST short)
        for key, shorts in CREST_OF.items():
            count = self.owned.get(key, 0)
            self.units += [(key, s) for s in shorts[:count]] if key == "tv" else [(key, shorts[0])] * min(count, 3)
        for key in HES_LIKE:
            self.units += [(key, key.upper())] * min(self.owned.get(key, 0), 3)
        self.sampler = Sampler(household, self.model, self.region)
        self.covered = set(CREST_OF) | set(HES_LIKE) | {"shower", "bath", "hot_water"}

    def occupancy(self, weekend, rng):
        kind = "we" if weekend else "wd"
        chain = self.p["tpm"][f"{self.n}|{kind}"]
        labels, matrix = chain["labels"], np.asarray(chain["matrix"])
        home = np.array([int(lab[0]) for lab in labels])
        awake = np.array([int(lab[1]) for lab in labels])
        start = np.asarray(self.p["start"][f"{self.n}|{kind}"], float)
        keep_home = rng.random() < max(0.0, self.p["uplift"][f"{self.n}|{kind}"])
        mask = (home > 0) if keep_home else np.ones(len(labels), bool)
        prob = start * mask
        state = rng.choice(len(labels), p=(prob if prob.sum() > 0 else start) / (prob.sum() if prob.sum() > 0 else start.sum()))
        out = [state]
        for t in range(143):
            row = matrix[t, state] * mask
            if row.sum() <= 0:
                row = matrix[t, state]
            if row.sum() <= 0:                                # an unseen state: stay
                out.append(state)
                continue
            state = rng.choice(len(labels), p=row / row.sum())
            out.append(state)
        return home[out], np.minimum(home[out], awake[out])

    def member_states(self, home, active):
        ids = [m.id for m in self.h.members]
        states = {}
        for i, mid in enumerate(ids):
            k = i % self.n
            per10 = np.where(k < active, HOME, np.where(k < home, ASLEEP, AWAY)).astype(np.int8)
            states[mid] = np.repeat(per10, 10)
        return states

    def day(self, when, rng, hourly_temperature=None, daily_mean_c=None):
        weekend = when.weekday() >= 5
        home, active = self.occupancy(weekend, rng)
        states = self.member_states(home, active)
        out = self.sampler.day(when, rng, hourly_temperature, daily_mean_c, states=states, skip_devices=self.covered)
        kind = "we" if weekend else "wd"
        act = np.repeat(active, 10)
        for key, short in self.units:
            app = self.p["appliances"][short]
            ad = app["regions"][CREST_DATABASE[self.region]]["ad"]
            out.events += self._runs(key, short, app, ad, act, kind, rng)
        shower_type = "electric" if self.owned.get("electric_shower", 0) else "pumped" if self.owned.get("pumped_shower", 0) else "mixer"
        for name, fx in self.p["fixtures"].items():
            if name == "SHOWER" and shower_type == "electric":
                continue                                      # CREST's ELEC_SHOWER appliance supplies these showers
            starts = self._switch_ons(fx["profile"], fx["ad"], act, kind, rng, int(math.ceil(fx["cycle_min"])), fx["restart_min"])
            dist = np.asarray(self.p["volumes"]["tap" if name in ("BASIN", "SINK") else name.lower()], float)
            for s in starts:
                litres = float(rng.choice(len(dist), p=dist / dist.sum()))
                what = {"SHOWER": f"shower:{shower_type}", "BATH": "bath"}.get(name, "hot_water")
                out.draws.append((s, litres, what))
                if name == "SHOWER" and shower_type == "pumped":
                    out.events.append(Event("crest shower", "shower", s, s + max(1, int(round(litres / 9.26))), 1, None, "pumped"))
        return out

    def _activity(self, profile, kind, active_now, period):
        if profile == "ACTIVE_OCC":
            return 1.0 if active_now > 0 else 0.0
        if active_now <= 0:
            return 0.0
        return self.p["activity"][f"{kind}|{min(int(active_now), 5)}|{profile}"][period]

    def _switch_ons(self, profile, ad, act, kind, rng, cycle, restart):
        starts, busy_until = [], -1
        draws = rng.random(1440)
        for t in range(1440):
            if t < busy_until:
                continue
            prob = ad if profile == "LEVEL" else ad * self._activity(profile, kind, act[t], t // 10)
            if draws[t] < prob:
                starts.append(t)
                busy_until = t + cycle + int(restart)
        return starts

    def _runs(self, key, short, app, ad, act, kind, rng):
        """CREST appliance cycles of one unit as engine events (a paused cycle continues later as a new event)."""
        profile, events = app["profile"], []
        left = delay = 0
        on_since = None
        draws = rng.random(1440)
        for t in range(1440):
            running = left > 0
            paused = running and act[t] == 0 and profile not in NO_PAUSE
            if running and not paused:
                if on_since is None:
                    on_since = t
                left -= 1
                if left == 0:
                    events.append(Event(f"crest {short}", key, on_since, t + 1, 1, None))
                    on_since, delay = None, int(app["restart_min"])
                continue
            if on_since is not None:                         # paused: close the running part
                events.append(Event(f"crest {short}", key, on_since, t, 1, None))
                on_since = None
            if running:
                continue
            if delay > 0:
                delay -= 1
                continue
            prob = ad if profile == "LEVEL" else ad * self._activity(profile, kind, act[t], t // 10)
            if draws[t] < prob:
                left = int(round(70 * (-math.log(1 - rng.random())) ** 1.1)) if short.startswith("TV") else int(round(app["cycle_min"]))
                left = max(1, left)
        if on_since is not None:
            events.append(Event(f"crest {short}", key, on_since, 1440, 1, None))
        return events
