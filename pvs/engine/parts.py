"""The parts of the sampler and engine that the ablations switch off, and their constants.

Every part is on by default. A part, or one of the six groups of the paper's ablation table, is switched off with

    PVS_ENGINE_WITHOUT=climate          one group or part (comma list allowed)
    PVS_ENGINE_WITHOUT=all              every part, and one sampled day per date
    PVS_DAYS_PER_DATE=16                sampled days per simulated date (default 8)

No constant here was fitted to a meter reading of any dataset. Each one comes from the literature named beside it or is
marked ASSUMPTION.

Group "days": days_per_date
    The prediction for a date is the mean of DAYS_PER_DATE sampled days, the expected profile of the behaviour model.
Group "timing": routine_spread, window_spread
    A minimum day-to-day spread of member transitions and activity starts, and of the switch-on and switch-off times of
    devices that run while people are present.
Group "cooking": cooking_duty
    Hobs, ovens and hot plates draw a share of their rating over a cooking session, because they simmer and cycle on
    their thermostats. Not applied to CREST's own events, whose on-times are calibrated at full rating.
Group "climate": condition, ac_room, ac_heat, ac_cool_ref
    condition: a device that follows the outdoor temperature keeps its state while everyone present is asleep.
    ac_room: room air conditioners draw power per running unit, not through the thermal zone of the whole home.
    ac_heat: a room air conditioner that heats follows a heating load line.
    ac_cool_ref: the cooling set-point factor refers to the usual set point of the country.
Group "base_load": base_load_uk_ie, base_load_jp
    The always-on load a home draws beyond its fridges and the standby of its listed devices.
Group "local": base_load_uy, tank_loss_uy, shower_spread_uy, base_load_za
    Values that hold only for Uruguay or South Africa.
"""
import os

GROUPS = {"days": ("days_per_date",),
          "timing": ("routine_spread", "window_spread"),
          "cooking": ("cooking_duty",),
          "climate": ("condition", "ac_room", "ac_heat", "ac_cool_ref"),
          "base_load": ("base_load_uk_ie", "base_load_jp"),
          "local": ("base_load_uy", "tank_loss_uy", "shower_spread_uy", "base_load_za")}
ALL = frozenset(p for g in GROUPS.values() for p in g)
DEFAULT_DAYS = 8


def _read(text):
    """The set of parts named by a comma list of parts, groups or 'all'."""
    off = set()
    for name in (x.strip() for x in text.split(",") if x.strip()):
        if name == "all":
            off |= ALL
        elif name in GROUPS:
            off |= set(GROUPS[name])
        elif name in ALL:
            off.add(name)
        else:
            raise ValueError(f"PVS_ENGINE_WITHOUT: {name!r} is not one of all, {', '.join(GROUPS)}, {', '.join(sorted(ALL))}")
    return frozenset(off)


OFF = _read(os.environ.get("PVS_ENGINE_WITHOUT", ""))
DAYS_PER_DATE = int(os.environ.get("PVS_DAYS_PER_DATE", DEFAULT_DAYS))


def configure(without="", days_per_date=DEFAULT_DAYS):
    """Set the parts of this process and of the worker processes it starts (they read the environment)."""
    global OFF, DAYS_PER_DATE
    OFF, DAYS_PER_DATE = _read(without or ""), int(days_per_date)
    os.environ["PVS_ENGINE_WITHOUT"], os.environ["PVS_DAYS_PER_DATE"] = without or "", str(DAYS_PER_DATE)


def on(part):
    assert part in ALL, part
    return part not in OFF


def days_per_date():
    return DAYS_PER_DATE if on("days_per_date") else 1


# ---------------------------------------------------------------- timing
# Minimum spread (SD, minutes) of member transitions and activity starts. Actigraphy gives a within-person SD of 59 min
# for bedtime and 58 min for wake time (pooled datasets, PMC9649840) and about 1.1 h in 436 adults (Sleep 40(9), zsx109).
# Part of it is the weekday/weekend shift, which the plans model with separate patterns, so 45 min within a day type.
# Activity starts have no direct source and are taken as equal (ASSUMPTION).
ROUTINE_SD_MIN = 45.0
ACTIVITY_SD_MIN = 45.0
# Uruguay: over half of people vary the hour of their shower by 1-2 h from day to day (MIEM, Balance Nacional de Energia
# Util 2023; Procel PPH 2019; PUC-Rio 2015). The change between two days of one person has SD sigma x sqrt(2) and so a
# median of 0.954 sigma; "over half by 1 h or more" gives sigma >= 63 min, rounded to 65.
SHOWER_SD_MIN = {"UY": 65.0}

# ---------------------------------------------------------------- cooking
# Electric oven: 958 W mean event power / 2,125 W rating = 0.45. Electric cooker (hob and oven): 1,167 W mean event power,
# about 0.5 of a 2.4 kW hob (Household Electricity Survey 2012, Table A2 of DESNZ, Home Energy Model: FHS appliances
# assumptions, 2026, https://assets.publishing.service.gov.uk/media/69c29b88b920af63be1c7771/hemfhs-tp-05-fhs-appliances-assumptions.pdf).
# Induction and hot plates 0.5: induction cooks at 20-30% of rating (US DOE Better Buildings, Induction Cooktop Analysis,
# https://betterbuildingssolutioncenter.energy.gov/sites/default/files/attachments/Induction_Cooktop_Analysis_Report.pdf);
# hot plates modulate to 150-400 W while cooking (https://doi.org/10.3390/en17133318).
COOKING_DUTY = {"electric_hob": 0.5, "electric_oven": 0.45, "induction_cooker": 0.5, "hotplate": 0.5, "mini_oven": 0.45}

# ---------------------------------------------------------------- always-on load
# W a home draws beyond its fridges and the standby of its listed devices (router, chargers, set-top boxes, ...).
# UK, Ireland: the Household Electricity Survey 2012 (250 homes) measured a mean minimum load of about 170 W at 4 am,
# fridges and freezers less than half of it, standby 47-81 W (DECC/EST report R66141). The engine already holds about
# 115 W (cold appliances and device standby), which leaves 55 W.
BASE_LOAD_W = {"United Kingdom": 55.0, "Ireland": 55.0}
# Japan, by dwelling type: Ministry of the Environment household metering, greater Tokyo 2012-13, 36 homes
# (https://www.env.go.jp/content/900449221.pdf), lowest half hour of the mean profile minus fridges and listed standby,
# x 0.88 for the fall of standby to 2017-18: flat 12 W, house 47 W, Tokyo mix 20 W (range 10-35).
BASE_LOAD_JP_W = {"Japan": {"apartment": 12.0, "detached": 47.0, None: 20.0}}
# Uruguay: 20 W for homes that list only the router (ASSUMPTION, range 5-45 W; no measured floor was found).
BASE_LOAD_UY_W = {"Uruguay": 20.0}
# South Africa, by income group of the site: low 10 W (0-20), middle 30 W (15-45), affluent 45 W (25-85). Built up from the
# standby measured in Johannesburg homes (Shuma-Iwisi, PhD thesis, University of the Witwatersrand, 2009) minus the
# standby of the listed devices, plus alarm, electric fence, gate motor, router and clocks (ratings; shares ASSUMPTION).
BASE_LOAD_ZA_W = {"low": 10.0, "middle": 30.0, "affluent": 45.0}
ZA_SITE_GROUP = {"Greenturf": "middle", "Westridge": "middle", "Kabega": "affluent", "La Lucia": "affluent",
                 "Woodhill": "affluent"}                                  # every other DELM site is low-income
# Standing loss (W/K) of the 60 L Uruguayan water heater: stock mean of the label classes (MIEM, Balance Nacional de
# Energia Util, sector residencial, 2023).
TANK_LOSS_UY_W_PER_K = 1.40

# ---------------------------------------------------------------- room air conditioners, cooling
# Measured night draw of fixed-speed 1.5 TR units is about 0.60-0.65 of rated input in Hyderabad bedrooms, which matches
# the ISO 16358 load line (0 at 21 C, 1 at 35 C outdoor; 0.64 at 30 C). Inverter units draw about 0.45/0.65 of that at
# night and 1.2 x rated at pull-down. Pull-down runs at full output for about 45 min after switch-on. Each 1 F lower set
# point adds about 7% cooling energy (Florida Solar Energy Center), 12.6% per C, around the 24 C default of India's
# Bureau of Energy Efficiency.
AC_LOAD_LINE_C = (21.0, 35.0)
AC_PULL_MIN = 45
AC_INVERTER_RATIO = 0.45 / 0.65
AC_INVERTER_PULL = 1.2
AC_SETPOINT_REF_C = 24.0
AC_SETPOINT_SLOPE = 0.126
# Share of inverter units in the stock of the place and period, from sales-based stock estimates: Pakistan 2018-19 0.18
# (0.10-0.32), urban India 2018-20 0.19 (0.13-0.25), Sri Lanka 2023-24 0.40 (0.25-0.60, weak), Spain 2017-22 0.80, Japan
# 1.0 (every unit sold since the 2000s), Uruguay 2019-20 0.18 (0.08-0.35, ASSUMPTION from Argentine and Brazilian sales),
# South Africa 2004-14 0.1 (ASSUMPTION). Other countries (few air conditioners) count as fixed speed.
AC_INVERTER_SHARE = {"Pakistan": 0.18, "India": 0.19, "Sri Lanka": 0.40, "Spain": 0.80, "Japan": 1.0, "Uruguay": 0.18,
                     "South Africa": 0.1}
# Usual cooling set point where it is not 24 C. Japan: 26/27/28 C in 18-20/30/30% of Tokyo homes, and metered 2.2-2.5 kW
# units draw 311-343 W while cooling against 550 W rated input.
AC_COOL_REF_C = {"Japan": 27.0}

# ---------------------------------------------------------------- room air conditioners, heating
# Draw per running unit as a share of the rated heating input R (JIS C 9612 heating load line, catalogue inputs, metered
# units). Load L = clip((17 - T) / 17, 0, 1) of the outdoor temperature T; set-point factor S = clip(1 + 0.10 (sp - ref),
# 0.5, 1.5) around the country's mean set point; defrost D = 1.15 below 5 C on humid days (daily mean RH >= 80%).
# Fixed speed: min(L S D, 0.9 below 2 C else 1.0). Inverter: clip(0.80 L S D, 0.20, G), the 0.80 being a judgement.
# After switch-on a unit draws full output for 45 min (fixed speed) or G for 30 min (inverter), G = 1.4 in Japan, 1.2
# elsewhere. At 17 C or more only the fan runs, 25 W. R = rated cooling input x 1.0 (Japan), 0.88 (Uruguay), 0.92 (others).
AC_HEAT_ZERO_C = 17.0
AC_HEAT_FULL_C = 0.0
AC_HEAT_SLOPE = 0.10
AC_HEAT_SETPOINT_REF_C = {"Japan": 23.0, "Uruguay": 22.0, "Pakistan": 24.0, "India": 24.0}    # Japan measured, others ASSUMPTION
AC_HEAT_SETPOINT_DEFAULT_C = 22.0
AC_HEAT_INVERTER_FACTOR = 0.80
AC_HEAT_INVERTER_FLOOR = 0.20
AC_HEAT_PULL = {"Japan": 1.4}
AC_HEAT_PULL_DEFAULT = 1.2
AC_HEAT_PULL_MIN = (45, 30)                    # fixed speed, inverter
AC_HEAT_FAN_W = 25.0
AC_HEAT_INPUT_RATIO = {"Japan": 1.0, "Uruguay": 0.88}
AC_HEAT_INPUT_RATIO_DEFAULT = 0.92
AC_HEAT_DEFROST = (5.0, 80.0, 1.15)            # below 5 C and at 80% daily mean RH or more: x 1.15
AC_HEAT_DAY_MEAN_C = 15.0                      # a use without a condition heats on a day whose mean is below this


def always_on_w(household):
    """The always-on load of the home's country (W), summed over the parts that are switched on."""
    watts = 0.0
    if on("base_load_uk_ie"):
        watts += BASE_LOAD_W.get(household.country, 0.0)
    if on("base_load_jp"):
        by_dwelling = BASE_LOAD_JP_W.get(household.country)
        watts += 0.0 if by_dwelling is None else by_dwelling.get(household.dwelling.type, by_dwelling[None])
    if on("base_load_uy"):
        watts += BASE_LOAD_UY_W.get(household.country, 0.0)
    if on("base_load_za") and household.country == "South Africa":
        watts += BASE_LOAD_ZA_W[ZA_SITE_GROUP.get(household.region, "low")]
    return watts
