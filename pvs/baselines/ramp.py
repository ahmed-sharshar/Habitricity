"""RAMP as published: the open-source stochastic demand model of Lombardi et al. (2019, Energy 177, 433-444,
https://doi.org/10.1016/j.energy.2019.04.097; JOSS 2024, https://doi.org/10.21105/joss.06418), package rampdemand 0.5.2,
run unmodified (serial route, package calibration constants: peak_enlarge 0.15, mu_peak 0.5, s_peak 0.5, op_factor 0.5).
RAMP computes the power itself (appliance power x stochastic switch-on events inside windows of use); our engine is not
used.

What RAMP gets per household (the facts the other baselines get, nothing from any meter):
- appliances: what the survey recorded, and where a dataset records no appliances, the typical inventory of its place and
  period (pvs/data/assumed.py, national statistics), as the RAMP authors give every household of a user type the
  average inventory of the type (2019 paper, Table 3). Six of the twelve
  datasets record no appliance, and RAMP has no ownership data of its own;
- one Appliance per appliance type with number = units (the authors' convention: one type with numerosity, func_time =
  time the type is in use), power = our device library's rating (shared by every method), standby not modelled (RAMP
  has none);
- hours of use where the survey records them (CER classes read as in pvs/baselines/survey.py; RECON-SL hours last week,
  fans and air conditioners by the survey's day 06-18 and night 18-06); windows, randomness and frequency of use from
  published RAMP household inputs: tier 1 = the 2019 paper's El Espino households and the authors' package and docs
  examples (TEMPLATES), tier 2 = later published RAMP household inputs chosen by a fixed rule per dataset (TIER2, ASSIGN;
  see there); an appliance with neither a recorded time of use nor a published row is left out (reported);
- the paper's own seasonal inputs, which need only date, place and weather: evening windows start at the local sunset of
  the simulated date (paper Table 4, monthly dusk), the fridge duty-cycle set follows the month's temperature (paper
  Appendix A, Table 7), and the archetypes' fans and air conditioners follow their cooling regime by month.
One household = one User(num_users=1) in its own UseCase; the prediction is the mean of K independent RAMP days per
date (K = parts.DAYS_PER_DATE, as for the engine), each seeded from (home, date, k).
"""
import contextlib
import inspect
import io
import math
import random
import warnings
import zlib
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from pvs import devices as D
from pvs.baselines import fixed
from pvs.data import assumed, weather as WX
from pvs.engine import parts, simulate as S

warnings.filterwarnings("ignore", module=r"ramp(\..*)?")
INPUTS = Path(__file__).resolve().parent / "ramp_inputs"

# ---------------------------------------------------------------- tier 1
# each template is the El Espino household class that owns the appliance with the most households (LI 45 > HMI 38 >
# LMI 34 > HI 11), from the paper's input files (tag v.0.1-pre, April.py), or a value the authors ship in the package or
# docs. "S" in a window = the local sunset of the simulated date (the paper's dusk).
# (func_time min, windows, r_t, func_cycle min, r_w, extra Appliance arguments, source)
_TV_W = ((750, 840), ("S", 1440), (0, 30))
TEMPLATES = {
    "lamp": (120, (("S", 1440), (0, 30)), 0.2, 10, 0.35, {}, "El Espino indoor bulb (all classes)"),
    "tv": (90, _TV_W, 0.1, 5, 0.35, {}, "El Espino LI TV"),
    "set_top_box": (60, _TV_W, 0.1, 5, 0.35, {}, "El Espino LI antenna"),
    "dvd_player": (30, _TV_W, 0.1, 5, 0.35, {}, "El Espino LI DVD"),
    "radio": (60, ((390, 450), ("S1140", 1260)), 0.1, 5, 0.35, {}, "El Espino HMI radio (evening from dusk, at most 19:00)"),
    "phone_charger": (300, ((1080, 1440),), 0.2, 5, 0.35, {}, "El Espino LI phone charger"),
    "mixer_grinder": (30, ((420, 450), (660, 750), (1020, 1170)), 0.1, 1, 0.35, {"occasional_use": 0.33}, "El Espino HMI mixer"),
    "computer": (210, ((480, 750),), 0.0, 210, 0.0, {"occasional_use": 0.5}, "docs example 'Household computer'"),
    "printer": (30, ((510, 750), (810, 1080)), 0.1, 5, 0.35, {}, "El Espino school printer"),
    "shower": (15, ((390, 540), (1080, 1200)), 0.1, 3, 0.2, {"thermal_p_var": 0.2}, "input_file_2 shower; ECOS 2020: 8 min x members"),
}
TEMPLATE_OF = {"tv": "tv", "tv_small": "tv", "tv_large": "tv", "set_top_box": "set_top_box", "dvd_player": "dvd_player",
               "recorder": "dvd_player", "radio": "radio", "hifi": "radio", "cd_player": "radio",
               "phone_charger": "phone_charger", "mixer_grinder": "mixer_grinder", "desktop_pc": "computer",
               "laptop": "computer", "printer": "printer", "electric_shower": "shower", "instant_water_heater": "shower"}
# appliances with a recorded time of use but no published row: the package defaults: one 24-h window,
# r_t 0, func_cycle 1, r_w 0; cooking keeps the cooking example's r_t, cycle and power variability; ironing 3 days a week
COOKING = {"electric_hob", "hotplate", "induction_cooker", "electric_oven", "mini_oven", "rice_cooker", "microwave",
           "air_fryer", "electric_frying_pan", "toaster", "kettle", "slow_cooker"}
PACKAGE_DEFAULT = (None, ((0, 1440),), 0.0, 1, 0.0, {}, "package defaults (24-h window)")
COOKING_DEFAULT = (None, ((0, 1440),), 0.15, 10, 0.0, {"thermal_p_var": 0.2}, "input_file_3 cooking (r_t, cycle, power variability); 24-h window")
IRON_DEFAULT = (None, ((0, 1440),), 0.0, 1, 0.0, {"occasional_use": 3 / 7}, "paper Fig. 4 (ironing 3 days a week); package defaults")

# ---------------------------------------------------------------- tier 2
# Sources: SSA = Stevanato 2026 RAMP archetypes of rural Sub-Saharan Africa (zenodo 22832973; fans T3, others T5);
# NP = Clements et al. 2021 Nepal (Bristol archive input_file_1.py, household type 3, heater type 5); TC = Stevanato et
# al. 2020 Toconao, Chile (class LI unless only HI owns it); BO = CIE-UMSS RAMP_Bolivia LL_thermal_comfort.py; TH = Hart
# & Breitner 2022 Table 1 (rural Thailand; r_t, r_w not reported -> 0; occasional_use = days a year / 365); EU =
# RAMP-EU-Cooking country files (ramp_inputs/eu_cooking); IF3 = the package's ramp/example/input_file_3.py.
# (func_time, windows, r_t, func_cycle, r_w, extra, source); "occ_month" = the archetypes' monthly occasional_use
TIER2 = {
    ("fan", "SSA"): [(300, ((420, 540), (1020, 1200)), 0.2, 15, 0.35, {"occ_month": "fan"}, "SSA archetypes T3 MI_Fan")],
    ("fan", "BO"): [(540, ((540, 1200),), 0.27, 30, 0.35, {}, "RAMP_Bolivia LL_thermal_comfort HSC_Fan")],
    ("fan", "TH"): [(530, ((1110, 1440),), 0.0, 30, 0.0, {"occasional_use": 210 / 365}, "Hart 2022 Table 1 Fan")],
    ("ac", "SSA"): [(120, ((720, 900), (1020, 1260)), 0.2, 15, 0.35, {"occ_month": "ac"}, "SSA archetypes T5 HI_Air_Conditioner")],
    ("ac", "TH"): [(180, ((1200, 1440),), 0.0, 30, 0.0, {"occasional_use": 90 / 365}, "Hart 2022 Table 1 Air Conditioner")],
    ("heater", "NP"): [(120, ((0, 420), (1260, 1440)), 0.5, 30, 0.3, {"occasional_use": 0.2}, "Clements 2021 HHs5_Heater")],
    ("water_heater", "SSA"): [(60, ((360, 600), (720, 840), (1140, 1320)), 0.2, 15, 0.35, {"thermal_p_var": 0.3},
                               "SSA archetypes T5 HI_water_heater")],
    ("water_heater", "TH"): [(20, ((330, 450), (1110, 1440)), 0.0, 5, 0.0, {}, "Hart 2022 Table 1 Water Heater")],
    ("washing_machine", "TC"): [(60, ((540, 720),), 0.1, 1, 0.35, {"occasional_use": 0.14}, "Toconao HI_WMachine")],
    ("washing_machine", "TH"): [(45, ((0, 1440),), 0.0, 45, 0.0, {"occasional_use": 90 / 365}, "Hart 2022 Table 1 Washing Machine")],
    ("kettle", "NP"): [(20, ((300, 540), (960, 1200)), 0.6, 4, 0.3, {"occasional_use": 0.2}, "Clements 2021 HHs3_WH")],
    ("kettle", "TC"): [(10, ((420, 540), (960, 1080)), 0.1, 1, 0.35, {}, "Toconao LI_Boiler")],
    ("toaster", "SSA"): [(5, ((360, 600), (720, 840), (1140, 1320)), 0.2, 1, 0.1, {"occasional_use": 0.33}, "SSA archetypes T5 HI_Toaster")],
    ("oven", "SSA"): [(60, ((720, 840), (1140, 1320)), 0.1, 10, 0.1, {"occasional_use": 0.2, "thermal_p_var": 0.4},
                       "SSA archetypes T5 HI_Oven")],
    ("rice_cooker", "NP"): [(30, ((300, 600),), 0.5, 45, 0.3, {"occasional_use": 0.2}, "Clements 2021 HHs3_RC"),
                            (30, ((960, 1200),), 0.5, 45, 0.3, {"occasional_use": 0.2}, "Clements 2021 HHs3_RC2")],
    ("rice_cooker", "TH"): [(110, ((330, 450), (1110, 1200)), 0.0, 20, 0.0, {}, "Hart 2022 Table 1 Rice Cooker")],
    ("iron", "SSA"): [(30, ((540, 720),), 0.2, 15, 0.35, {"wd_we_type": 1}, "SSA archetypes T5 HI_Iron (weekends)")],
    ("iron", "TC"): [(15, ((600, 1200),), 0.1, 1, 0.35, {"occasional_use": 0.2, "thermal_p_var": 0.4}, "Toconao LI_Iron")],
    ("iron", "TH"): [(20, ((330, 450), (1110, 1440)), 0.0, 5, 0.0, {"occasional_use": 90 / 365}, "Hart 2022 Table 1 Iron")],
    ("vacuum", "TH"): [(20, ((330, 450), (1110, 1440)), 0.0, 10, 0.0, {"occasional_use": 120 / 365}, "Hart 2022 Table 1 Vacuum Cleaner")],
    ("sewing_machine", "TH"): [(120, ((330, 450), (1110, 1440)), 0.0, 10, 0.0, {"occasional_use": 120 / 365},
                                "Hart 2022 Table 1 Sewing Machine")],
}
CLASS_OF = {"ceiling_fan": "fan", "pedestal_fan": "fan", "air_cooler": "fan",
            "air_conditioner": "ac", "air_conditioner_large": "ac",
            "plugin_heater": "heater", "electric_carpet": "heater", "oil_heater": "heater", "panel_heater": "heater",
            "bar_heater": "heater", "geyser": "water_heater", "immersion_heater": "water_heater",
            "washing_machine": "washing_machine", "washer_dryer": "washing_machine", "washer_dryer_hp": "washing_machine",
            "kettle": "kettle", "toaster": "toaster", "electric_oven": "oven", "mini_oven": "oven",
            "rice_cooker": "rice_cooker", "iron": "iron", "vacuum": "vacuum", "sewing_machine": "sewing_machine",
            "electric_hob": "hob", "hotplate": "hob", "induction_cooker": "hob"}
# the selection rule (same country > UN sub-region > continent > income group > any; ties SSA > NP > TC > BO > EU > IF3
# > TH > VN) applied per dataset group
GROUP = {"cer": "IE", "ideal": "UK", "goiener": "ES", "emarc": "SA", "ceew": "SA", "precon": "SA", "reconsl": "SA",
         "camsl": "JP", "minigrid_ke": "MG", "minigrid_ng": "MG", "delm_za": "ZA", "ecd_uy": "UY"}
_ALL = ("IE", "UK", "ES", "SA", "JP", "MG", "ZA", "UY")
_by = lambda **kw: {g: kw.get(g, kw.get("other")) for g in _ALL}  # noqa: E731
ASSIGN = {"fan": _by(IE="SSA", UK="SSA", ES="SSA", SA="TH", JP="TH", MG="SSA", ZA="SSA", UY="BO"),
          "ac": _by(SA="TH", JP="TH", other="SSA"),
          "heater": _by(other="NP"),
          "water_heater": _by(SA="TH", JP="TH", other="SSA"),
          "washing_machine": _by(SA="TH", JP="TH", ZA="TH", other="TC"),
          "kettle": _by(IE="TC", UK="TC", ES="TC", UY="TC", other="NP"),
          "toaster": _by(other="SSA"), "oven": _by(other="SSA"),
          "rice_cooker": _by(ZA="TH", other="NP"),
          "iron": _by(IE="TC", UK="TC", ES="TC", UY="TC", SA="TH", JP="TH", other="SSA"),
          "vacuum": _by(other="TH"), "sewing_machine": _by(other="TH"),
          "hob": _by(IE="EU:IE", UK="EU:UK", ES="EU:ES", other="IF3")}
# archetypes' monthly occasional_use by cooling regime (fan T3, air conditioner T5; 0 = not used that month)
OCC_MONTH = {("fan", "AY"): [0.5] * 12,
             ("fan", "OM"): [0.75, 0.5, 0.25, 0, 0, 0, 0, 0, 0, 0.25, 0.5, 0.75],
             ("fan", "AS"): [0, 0, 0, 0.25, 0.5, 0.75, 0.75, 0.5, 0.25, 0, 0, 0],
             ("ac", "AY"): [0.2] * 12,
             ("ac", "OM"): [0.3, 0.2, 0.1, 0, 0, 0, 0, 0, 0, 0.1, 0.2, 0.3],
             ("ac", "AS"): [0, 0, 0, 0.1, 0.2, 0.3, 0.3, 0.2, 0.1, 0, 0, 0]}
COOK_NOMINAL_W = {"EU": 1500.0, "IF3": 1800.0}     # the source's hob power; the block is scaled to our library rating

# fridge and freezer duty cycles (paper Appendix A, Table 7): 30-min cycles, compressor on 1/3 (standard), 1/2
# (intermediate), 2/3 (intensive), listed in the paper's order; p_on = the library rating, p_off = 5 W; season type from
# the month's mean daily maximum (thresholds read off the paper's Fig. 12, El Espino)
FRIDGE_OFF_W = 5.0
FRIDGE_CYCLES = {"hot": [((480, 1200),), ((300, 479),), ((0, 299), (1201, 1440))],
                 "warm": [((580, 1080),), ((300, 579),), ((0, 299), (1081, 1440))],
                 "cold": [((480, 1200),), ((0, 479), (1201, 1440))]}
FRIDGE_ON_MIN = {"hot": (20, 15, 10), "warm": (20, 15, 10), "cold": (15, 10)}
HOT_C, WARM_C = 30.5, 28.0
# CER survey classes, the obvious reading (as pvs/baselines/survey.py)
LOADS = {"1": 0.5, "2": 1.0, "3": 2.5, "4": 4.0}
USE_MIN = {"1": 15.0, "2": 45.0, "3": 90.0, "4": 150.0}
SHOWER_MIN = {"1": 3.0, "2": 7.5, "3": 15.0, "4": 30.0}
SCREEN_H = {"1": 0.5, "2": 2.0, "3": 4.0, "4": 6.0}
DAY, NIGHT = ((360, 1080),), ((1080, 1440), (0, 360))     # RECON-SL survey day 06-18 and night 18-06


def sunset_minute(lat, lon, day, tz):
    """Local clock minute of sunset (NOAA general solar position, zenith 90.833 deg), DST respected."""
    n = day.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g)
                    - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    phi = math.radians(lat)
    x = math.cos(math.radians(90.833)) / (math.cos(phi) * math.cos(decl)) - math.tan(phi) * math.tan(decl)
    ha = math.degrees(math.acos(max(-1.0, min(1.0, x))))
    utc = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(minutes=720 - 4 * lon - eqt + 4 * ha)
    local = utc.astimezone(ZoneInfo(tz))
    return int(np.clip(local.hour * 60 + local.minute, 900, 1380))


@lru_cache(maxsize=256)
def _monthly_max(lat, lon, tz):
    frame = WX.load(WX.name_for(lat, lon))
    local = frame.set_index("time_utc").tz_convert(tz)["temperature_c"]
    daily = local.groupby(local.index.date).max()
    months = {}
    for d, v in daily.items():
        months.setdefault((d.year, d.month), []).append(v)
    return {k: float(np.mean(v)) for k, v in months.items()}


def fridge_season(household, day):
    t = _monthly_max(household.latitude, household.longitude, household.timezone).get((day.year, day.month))
    return "cold" if t is None or t < WARM_C else "hot" if t >= HOT_C else "warm"


def regime(lat):
    """The archetypes' cooling regime by latitude (cooling_regimes.csv): within 10 deg all year, south October-March,
    north April-September."""
    return "AY" if abs(lat) <= 10 else "OM" if lat < 0 else "AS"


# ---------------------------------------------------------------- published cooking blocks, replayed from their files
class _Calls:
    """Records the calls a RAMP input file makes on one appliance."""
    def __init__(self, args, kwargs):
        self.init, self.calls = (args, kwargs), []

    def __getattr__(self, name):
        return lambda *a, **k: self.calls.append((name, a, k))


class _NewUser:                                  # rampdemand 0.5.2 API (ramp/example/input_file_3.py)
    def __init__(self, user_name="", num_users=1, user_preference=0, **_):
        self.name, self.user_preference, self.apps = user_name, user_preference, []

    def add_appliance(self, *a, **k):
        self.apps.append(_Calls(a, k))
        return self.apps[-1]


class _LegacyUser:                               # RAMP v0.2 API (RAMP-EU-Cooking files)
    def __init__(self, name="", n_users=1, us_pref=0, consumer_type_share=(), consumer_type_freq=(), real_scale=1):
        self.name, self.user_preference, self.apps = name, us_pref, []
        self.p_cook = 1.0 - float(np.dot(consumer_type_share, consumer_type_freq))   # a user is skipped when U <= freq

    def Appliance(self, user, *a, **k):          # noqa: N802 (the legacy name)
        self.apps.append(_Calls(a, k))
        return self.apps[-1]


_LEGACY_ARGS = ("number", "power", "num_windows", "func_time", "time_fraction_random_variability", "func_cycle", "fixed",
                "fixed_cycle", "occasional_use", "flat", "thermal_p_var", "pref_index", "wd_we_type")
_LEGACY_KW = {"n": "number", "P": "power", "w": "num_windows", "t": "func_time", "r_t": "time_fraction_random_variability",
              "c": "func_cycle", "thermal_P_var": "thermal_p_var"}
_CYCLE_KW = {"P_11": "p_11", "P_12": "p_12", "P_21": "p_21", "P_22": "p_22", "P_31": "p_31", "P_32": "p_32"}


def _normalise(app, legacy):
    from ramp.core.core import Appliance
    a, k = app.init
    if legacy:
        args = dict(zip(_LEGACY_ARGS, a)) | {_LEGACY_KW.get(x, x): v for x, v in k.items()}
    else:
        sig = inspect.signature(Appliance.__init__)
        args = dict(sig.bind_partial(None, None, *a, **k).arguments)
        args.pop("self"), args.pop("user")
    row = {"args": args, "windows": None, "cycles": [], "cw": {}}
    for name, ca, ck in app.calls:
        ck = {_CYCLE_KW.get(x, x): v for x, v in ck.items()}
        if name == "windows":
            w = dict(zip(("window_1", "window_2", "random_var_w", "window_3"), ca)) | {
                {"w1": "window_1", "w2": "window_2", "r_w": "random_var_w", "w3": "window_3"}.get(x, x): v for x, v in ck.items()}
            row["windows"] = w
        elif name.startswith("specific_cycle_"):
            n = int(name[-1])
            names = (f"p_{n}1", f"t_{n}1", f"p_{n}2", f"t_{n}2", f"r_c{n}")
            row["cycles"].append((n, dict(zip(names, ca)) | ck))
        elif name == "cycle_behaviour":
            row["cw"] = dict(zip(("cw11", "cw12", "cw21", "cw22", "cw31", "cw32"), ca)) | ck
    return row


@lru_cache(maxsize=8)
def _cooking_source(code):
    """{user name: (p_cook, user_preference, [normalised appliance rows])} of a published cooking input file."""
    if code == "IF3":
        import ramp.example
        path, legacy, stub = Path(ramp.example.__file__).parent / "input_file_3.py", False, {"User": _NewUser}
    else:
        path, legacy = INPUTS / "eu_cooking" / f"{code.split(':')[1]}.py", True
        stub = {"User": _LegacyUser, "np": np}
    text = "\n".join(line for line in path.read_text().splitlines() if not line.lstrip().startswith(("from ", "import ")))
    scope = dict(stub)
    exec(compile(text, str(path), "exec"), scope)                # data-only input files, copied unmodified
    users = [v for v in scope["User_list"]]
    return {u.name: (getattr(u, "p_cook", 1.0), u.user_preference, [_normalise(x, legacy) for x in u.apps]) for u in users}


def _cooking_rows(household, key, power_w, code, recorded_min):
    """The published cooking block of the household: EU = its country file, family type 1 (<= 3 people) or 2, a or b
    by a stable hash of the home (the source splits users 50/50); IF3 = the package example as published. Powers scaled
    by our hob rating / the source's nominal hob; a recorded daily cooking time scales the block's times to it."""
    source = _cooking_source(code)
    if code == "IF3":
        users = list(source.items())
    else:
        size = household.n_people or len(household.members) or 2
        variant = f"{1 if size <= 3 else 2}{'ab'[zlib.crc32(household.id.encode()) % 2]}"
        users = [(n, v) for n, v in source.items() if n.startswith(f"family type {variant} ")]
    scale = power_w / COOK_NOMINAL_W[code.split(":")[0]]
    rows = []
    for name, (p_cook, pref, apps) in users:
        meal = name.rsplit(" ", 1)[-1] if code != "IF3" else None
        for i, app in enumerate(apps):
            a = dict(app["args"])
            w = app["windows"] or {}
            spec = [tuple(w[k]) for k in ("window_1", "window_2", "window_3") if w.get(k) is not None]
            extra = {k: a[k] for k in ("fixed", "fixed_cycle", "occasional_use", "thermal_p_var", "pref_index", "wd_we_type")
                     if k in a}
            cycles = [(n, {k: (v * scale if k.startswith("p_") else v) for k, v in c.items()}) for n, c in app["cycles"]]
            cw = app["cw"]
            if code != "IF3" and extra.get("fixed_cycle") == 1:
                # RAMP v0.2 (the files' engine) gave an event outside the cycle windows cycle 3, which equals cycle 1 for
                # a one-cycle dish, so the windows constrained nothing; 0.5.2 redraws such events instead (endless in
                # ES.py, whose lunch [780,960] misses its cycle window [660,780]). Cycle 1 over the whole day keeps v0.2.
                cw = {"cw11": [0, 1440], "cw12": [0, 0]}
            rows.append({"key": f"{key}:{meal or 'meal'}:{i}", "number": 1, "power": a.get("power", 0) * scale,
                         "func_time": a.get("func_time", 0), "spec": spec, "r_t": a.get("time_fraction_random_variability", 0),
                         "func_cycle": a.get("func_cycle", 1), "r_w": w.get("random_var_w", 0), "extra": extra,
                         "cycles": cycles, "cw": cw, "meal": (meal, p_cook) if meal else None,
                         "user_preference": pref, "source": f"published cooking block {code}"})
    if recorded_min:
        nominal = sum(r["func_time"] * (r["meal"][1] if r["meal"] else 1.0) * r["extra"].get("occasional_use", 1.0)
                      for r in rows if not r["extra"].get("pref_index"))
        nominal += sum(r["func_time"] for r in rows if r["extra"].get("pref_index")) / max(1, max(r["user_preference"] for r in rows))
        f = recorded_min / nominal if nominal else 1.0
        for r in rows:
            r["func_time"] = max(1, r["func_time"] * f)
            r["source"] += f" (times x {f:.2f} to the recorded cooking time)"
    return rows


# ---------------------------------------------------------------- per household
def _windows(spec, sunset):
    out = []
    for a, b in spec:
        a = sunset if a == "S" else min(sunset, int(a[1:])) if isinstance(a, str) else a
        if b > a:
            out.append([int(a), int(b)])
    return out


def _fit(func_time, windows, r_w):
    """A time of use longer than the windows allow moves the start of the day's latest window
    earlier until the total window is func_time / (1 - r_w); if that is impossible, one 24-h window, r_w 0."""
    total = sum(b - a for a, b in windows)
    need = func_time / (1 - r_w) if r_w < 1 else func_time
    if total >= need:
        return windows, r_w
    last = max(range(len(windows)), key=lambda i: windows[i][0])
    start = windows[last][0] - int(math.ceil(need - total))
    others = [w for i, w in enumerate(windows) if i != last]
    if start >= 0 and all(b <= start or a >= windows[last][1] for a, b in others):
        return [w if i != last else [start, w[1]] for i, w in enumerate(windows)], r_w
    return [[0, 1440]], 0.0


def _frequency(extra):
    """Share of days the row is used: occasional_use x the weekday/weekend share of wd_we_type."""
    return extra.get("occasional_use", 1.0) * {0: 5 / 7, 1: 2 / 7}.get(extra.get("wd_we_type", 2), 1.0)


def _row(key, units, power, func_time, spec, r_t, cycle, r_w, extra, source):
    return {"key": key, "number": int(max(1, round(units))), "power": float(power), "func_time": func_time,
            "spec": spec, "r_t": r_t, "func_cycle": cycle, "r_w": r_w, "extra": dict(extra), "source": source}


def recorded_minutes(household):
    """{key: (minutes, windows or None, share of days used or None)} from the survey, where it records a time of use:
    with a share of days (CER loads per day) the minutes are those of a day of use; without one, an average over all
    days. Answers summed over units (RECON-SL) are divided by the units, as the type's time of use."""
    usage = household.meta.get("usage") or {}
    devices = household.devices
    out = {}
    if household.dataset == "cer":
        for key, code in (usage.get("loads_per_day") or {}).items():
            if devices.get(key) and code in LOADS:
                loads = LOADS[code]
                out[key] = (D.get(key, household.device_region).cycle_min * max(1.0, loads), None, min(1.0, loads))
        minutes = usage.get("minutes_per_day") or {}
        for key in ("electric_shower", "pumped_shower", "plugin_heater", "water_pump", "immersion_heater"):
            table = SHOWER_MIN if key.endswith("shower") else USE_MIN
            if devices.get(key) and minutes.get(key) in table:
                out[key] = (table[minutes[key]], None, None)
        if minutes.get("electric_cooker") in USE_MIN:            # the survey's cooker: hob 0.6, oven 0.4 (survey rules)
            for key, share in (("electric_hob", 0.6), ("electric_oven", 0.4)):
                if devices.get(key):
                    out[key] = (share * USE_MIN[minutes["electric_cooker"]], None, None)
        screens = usage.get("screen_hours") or {}
        tv = sum(SCREEN_H.get(screens.get(k), 0) for k in ("tv_small", "tv_large"))
        if devices.get("tv") and tv:
            out["tv"] = (60 * tv, None, None)
        for key in ("desktop_pc", "laptop", "games_console"):
            if devices.get(key) and screens.get(key) in SCREEN_H:
                out[key] = (60 * SCREEN_H[screens[key]], None, None)
    elif household.dataset == "reconsl":
        for key, hours in (usage.get("appliance_hours_week") or {}).items():
            if devices.get(key) and key not in ("fridge", "fridge_freezer"):
                out[key] = (hours * 60 / 7 / devices[key], None, None)
        for key, (day_h, night_h) in (usage.get("fan_hours_week") or {}).items():
            if devices.get(key):
                out[key + "@day"] = (day_h * 60 / 7 / devices[key], DAY, None)
                out[key + "@night"] = (night_h * 60 / 7 / devices[key], NIGHT, None)
        ac = usage.get("ac_hours_week")
        if ac and devices.get("air_conditioner"):
            out["air_conditioner@day"] = (ac[0] * 60 / 7 / devices["air_conditioner"], DAY, None)
            out["air_conditioner@night"] = (ac[1] * 60 / 7 / devices["air_conditioner"], NIGHT, None)
        bulbs = usage.get("bulb_hours_week")
        if bulbs:
            out["lamp@day"] = (bulbs[0] * 60 / 7, DAY, None)            # bulb-hours, divided by the points below
            out["lamp@night"] = (bulbs[1] * 60 / 7, NIGHT, None)
    return out


def _published(key, group, lat, month):
    """The published rows for an appliance type (tier 1 template, else tier 2 by the selection rule), with the month's
    occasional_use where the source varies it; [] if the source does not use it this month; None if none is published."""
    if TEMPLATE_OF.get(key):
        return [TEMPLATES[TEMPLATE_OF[key]]]
    cls = CLASS_OF.get(key)
    if not cls or cls == "hob" or not ASSIGN.get(cls, {}).get(group):
        return None
    out = []
    for func_time, spec, r_t, cycle, r_w, extra, source in TIER2[(cls, ASSIGN[cls][group])]:
        extra = dict(extra)
        if "occ_month" in extra:
            occ = OCC_MONTH[(extra.pop("occ_month"), regime(lat))][month - 1]
            if occ == 0:
                continue
            extra["occasional_use"] = occ
        out.append((func_time, spec, r_t, cycle, r_w, extra, source))
    return out


def inputs(household, day):
    """The RAMP appliance rows of one household on one date, the appliances left out for lack of a time of use, and the
    fridge season type."""
    h = assumed.complete(household, devices=True)
    region, group = h.device_region, GROUP.get(h.dataset)
    model = fixed.model(h)                                      # light points and lamp mix, as every method
    sunset = sunset_minute(h.latitude, h.longitude, day, h.timezone)
    recorded = recorded_minutes(h)
    rows, left_out = [], []
    points = h.light_points or model.lighting.light_points or 0
    lamp_w = S.lamp_watts(h, model, region)
    if points:
        lamp_rec = {k: v for k, v in recorded.items() if k.startswith("lamp@")}
        if lamp_rec:
            for k, (minutes, win, _) in lamp_rec.items():
                if minutes >= 1:
                    rows.append(_row(k, points, lamp_w, minutes / points, win, 0.2, 10, 0.35, {}, "survey bulb-hours / points"))
        else:
            rows.append(_row("lamp", points, lamp_w, *TEMPLATES["lamp"][:5], TEMPLATES["lamp"][5], TEMPLATES["lamp"][6]))
    cooked = False
    for key, units in h.devices.items():
        if not units or key == "light_points":
            continue
        try:
            dev = D.get(key, region)
        except KeyError:
            left_out.append((key, "no library row"))
            continue
        if dev.mode == "cold":
            rows.append({"key": key, "number": int(units), "power": float(dev.power_w), "cold": True,
                         "source": "paper Appendix A duty cycles"})
            continue
        if dev.mode in ("standby_only", "auxiliary", "lighting"):
            continue                                            # RAMP has no standby; lamps are counted as points
        mine = {k: v for k, v in recorded.items() if k == key or k.startswith(key + "@")}
        if CLASS_OF.get(key) == "hob" and group:
            if not cooked:
                minutes = sum(v[0] for v in mine.values()) or None
                rows += _cooking_rows(h, key, dev.power_w, ASSIGN["hob"][group], minutes)
                cooked = True
            continue
        published = _published(key, group, h.latitude, day.month)
        if mine:
            for k, (minutes, win, occ) in mine.items():
                if minutes < 1:
                    continue
                base = (published[0] if published else None) or (
                    COOKING_DEFAULT if key in COOKING else IRON_DEFAULT if key == "iron" else PACKAGE_DEFAULT)
                extra = dict(base[5])
                if occ is not None:                             # a recorded frequency replaces the published one
                    extra["occasional_use"], extra["wd_we_type"] = occ, 2
                else:                                           # the week's recorded time on the days the row is used
                    minutes = minutes / _frequency(extra)
                rows.append(_row(k, units, dev.power_w, minutes, win or base[1], base[2], base[3], base[4], extra,
                                 "survey time; " + base[6]))
        elif published:
            for func_time, spec, r_t, cycle, r_w, extra, source in published:
                if TEMPLATE_OF.get(key) == "shower" and h.n_people:
                    func_time = 8 * h.n_people
                rows.append(_row(key, units, dev.power_w, func_time, spec, r_t, cycle, r_w, extra, source))
        elif published is None:
            left_out.append((key, "no recorded time of use and no published row"))
    for r in rows:
        if r.get("cold"):
            continue
        windows = _windows(r["spec"], sunset)
        windows, r["r_w"] = _fit(r["func_time"], windows, r["r_w"])
        r["windows"] = windows
        total = sum(b - a for a, b in windows)
        r["func_time"] = int(round(min(r["func_time"], total)))
        r["func_cycle"] = int(max(1, min(r["func_cycle"], r["func_time"], int(0.99 * (1 - 2 * r["r_w"]) * total))))
    return rows, left_out, fridge_season(h, day)


def _user(rows, season):
    from ramp import User
    user = User(user_name="home", num_users=1, user_preference=max([r.get("user_preference", 0) for r in rows] + [0]))
    for r in rows:
        if r.get("cold"):
            cws = FRIDGE_CYCLES[season]
            app = user.add_appliance(name=r["key"], number=r["number"], power=r["power"], num_windows=1, func_time=1440,
                                     time_fraction_random_variability=0, func_cycle=30, fixed="yes", fixed_cycle=len(cws))
            app.windows([0, 1440], [0, 0])
            for i, (cw, on) in enumerate(zip(cws, FRIDGE_ON_MIN[season]), start=1):
                kw = {f"p_{i}1": r["power"], f"t_{i}1": on, f"p_{i}2": FRIDGE_OFF_W, f"t_{i}2": 30 - on, f"r_c{i}": 0,
                      f"cw{i}1": list(cw[0])}
                if len(cw) > 1:
                    kw[f"cw{i}2"] = list(cw[1])
                app.specific_cycle(cycle_num=i, **kw)
            continue
        w = r["windows"]
        app = user.add_appliance(name=r["key"], number=r["number"], power=r["power"], num_windows=len(w),
                                 func_time=r["func_time"], time_fraction_random_variability=r["r_t"],
                                 func_cycle=r["func_cycle"], **r["extra"])
        app.windows(w[0], w[1] if len(w) > 1 else None, r["r_w"], w[2] if len(w) > 2 else None)
        for n, kw in r.get("cycles", []):
            app.specific_cycle(cycle_num=n, **kw)
        if r.get("cw"):
            app.cycle_behaviour(**r["cw"])
    return user


class _NumpyKeepDim:
    """numpy for ramp/core/core.py with a squeeze that keeps one dimension. RAMP 0.5.2 crashes (IndexError on a 0-d
    array) when the users' theoretical maximum profile peaks at a single minute: UseCase.calc_peak_time_range squeezes
    argwhere(max) to a scalar and then indexes it. np.squeeze is called only there in core.py (the other squeezes are
    array methods), so every other case is unchanged; a one-minute peak window gives sigma 0, the peak at that minute."""

    def __getattr__(self, name):
        return getattr(np, name)

    @staticmethod
    def squeeze(a, *args, **kwargs):
        return np.atleast_1d(np.squeeze(a, *args, **kwargs))


def day_profile(household, day, k, rows=None, season=None):
    """One RAMP day of the household (W per minute, 1440 values), draw k of the date. A published cooking block's meal
    is cooked at home with the source's probability, one draw per meal for all its dishes."""
    from ramp import UseCase
    from ramp.core import core as ramp_core
    from ramp.core.utils import get_day_type
    if not isinstance(ramp_core.np, _NumpyKeepDim):
        ramp_core.np = _NumpyKeepDim()
    if rows is None:
        rows, _, season = inputs(household, day)
    for attempt in range(4):
        random.seed(zlib.crc32(f"ramp|{household.id}|{day.isoformat()}|{k}|{attempt}".encode()))
        meals = {}
        for r in rows:
            if r.get("meal") and r["meal"][0] not in meals:
                meals[r["meal"][0]] = random.random() < r["meal"][1]
        today = [r for r in rows if not r.get("meal") or meals[r["meal"][0]]]
        try:
            user = _user(today, season)
            with contextlib.redirect_stdout(io.StringIO()):
                uc = UseCase(name="home", users=[user], date_start=day.isoformat())
                uc.initialize(num_days=1)
            return user.generate_single_load_profile(prof_i=0, peak_time_range=uc.peak_time_range,
                                                     day_type=get_day_type(day))
        except (RecursionError, ValueError) as e:              # RAMP's random failures: redraw
            error = e
    raise RuntimeError(f"RAMP failed 4 times for {household.id} {day}: {error}")


def predict(household, task, days):
    """Expected hourly kWh (24 values): the mean over the dates of K RAMP days each."""
    hours = []
    for day in days:
        rows, _, season = inputs(household, day)
        for k in range(parts.DAYS_PER_DATE):
            watts = day_profile(household, day, k, rows, season)
            hours.append(watts.reshape(24, 60).mean(axis=1) / 1000.0)
    return np.mean(hours, axis=0)
