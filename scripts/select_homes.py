"""Choose the test homes: 30 per dataset (all 28 of PRECON), each with one season whose weekday and weekend are scored.

    python scripts/select_homes.py            # compare with configs/test_homes.json
    python scripts/select_homes.py --write    # replace configs/test_homes.json

The rule is the same for every dataset and never looks at a load:
- pool: homes of the test split (pvs/evaluation/split.py) with at least one season that has both a weekday and a weekend
  task. A unit is one (home, season) pair. In South Africa one profile per recorder is taken, because a recorder metered
  several homes, and the same homes again under new ids;
- strata: per dataset a few dimensions from survey answers and metadata (place, household, dwelling, tariff, ...) plus
  the season;
- targets: each level of a dimension gets a share of the homes proportional to the square root of its pool size, a
  compromise between proportional and equal allocation. Seasons get equal shares;
- pick: repeatedly the unit whose levels are most under-filled (sum over dimensions of (target - taken) / target), at
  most one unit per home. Ties go to the lowest salted sha256 rank, so the choice is random but reproducible.
"""
import argparse
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pvs import devices as D  # noqa: E402
from pvs.engine import parts  # noqa: E402
from pvs.evaluation import homes as H, split, tasks as T  # noqa: E402
from pvs.paths import CONFIGS  # noqa: E402

SALT, HOMES, TAKE_ALL = "pvs-test-homes-2026-12-08", 30, ("precon",)
UY_STRATUM = {"Montevideo": "Montevideo", "Canelones": "metro", "San Jose": "metro", "Maldonado": "east coast",
              "Rocha": "east coast", "Colonia": "littoral", "Soriano": "littoral", "Rio Negro": "littoral",
              "Paysandu": "littoral", "Salto": "littoral", "Artigas": "north", "Rivera": "north", "Tacuarembo": "north",
              "Cerro Largo": "north", "Durazno": "centre", "Flores": "centre", "Florida": "centre",
              "Lavalleja": "centre", "Treinta y Tres": "centre"}     # the strata of pvs/context/cards/UY.md


def people(h):
    return h.n_people or (len(h.members) if h.members else None)


def band(x, edges, labels, unknown="unknown"):
    if x is None:
        return unknown
    for e, lab in zip(edges, labels):
        if x <= e:
            return lab
    return labels[-1]


def size4(h):
    return band(people(h), (1, 2, 3), ("1 person", "2 people", "3 people", "4+ people"))


def has_ac(h):
    return "AC" if any(h.devices.get(k, 0) for k in D.AC_KEYS) else "no AC"


def cer_heating(h):
    s = set(h.systems.space_heating)
    if s & {"electric_storage", "electric_direct", "heat_pump"}:
        return "electric"
    for key, lab in (("oil_boiler", "oil"), ("gas_boiler", "gas"), ("solid_fuel", "solid fuel")):
        if key in s:
            return lab
    return "other/none"


def cer_work(h):
    job = h.meta.get("employment_chief_earner")
    return {"employee": "in work", "self_employed": "in work", "retired": "retired"}.get(job, "not in work" if job else "unknown")


def ideal_era(h):
    era = h.meta.get("build_era") or ""
    if era in ("Before 1850", "1850-1899", "1900-1918"):
        return "before 1919"
    if era in ("1919-1930", "1931-1944", "1945-1964", "1965-1980"):
        return "1919-1980"
    return "1981 or later" if era else "unknown"


def lk_cooking(h):
    c = set(h.systems.cooking)
    return "biomass" if "biomass" in c else "electric + gas" if "electric" in c else "LPG/other"


def es_power(h):
    p = max((max((t.get("power_kw") or {}).values() or [0]) for t in h.meta.get("tariffs") or []), default=0) or None
    return band(p, (3.45, 4.6, 5.75), ("<=3.45 kW", "3.46-4.6 kW", "4.61-5.75 kW", ">5.75 kW"))


def es_tariff(h):
    names = {t.get("tariff") for t in h.meta.get("tariffs") or []}
    if any(n and n.startswith("2.0DH") for n in names):
        return "voluntary time-of-use (2.0DHA/DHS)"
    return "flat 2.0A" if "2.0A" in names else "2.0TD only (from June 2021)" if "2.0TD" in names else "other"


def uy_tariff(h):
    t = h.meta.get("tariff")
    return {"TRS": "simple residential", "TRD": "time-of-use", "TRT": "time-of-use"}.get(t, "basic-consumption (social)" if t else "unknown")


def za_era(h):
    y = min(h.meta.get("years") or [0]) or None
    return band(y, (2007, 2011), ("2004-2007", "2008-2011", "2012-2014"))


# The strata of each dataset: {dimension name: function(household) -> level}. The season is added to every one.
DIMENSIONS = {
    "emarc": {"district": lambda h: h.region, "survey type": lambda h: h.meta.get("household_type"),
              "area": lambda h: h.meta.get("area_type"),
              "household size": lambda h: band(people(h), (3, 5), ("1-3", "4-5", "6+"))},
    "reconsl": {"area": lambda h: h.region if h.region in ("Moratuwa North", "Moratuwa South", "Keselwatta", "Panadura") else "other areas",
                "household size": lambda h: band(people(h), (2, 4, 6), ("1-2", "3-4", "5-6", "7+")),
                "air conditioner": has_ac,
                "electric water heater": lambda h: "yes" if "electric_geyser" in h.systems.water_heating else "no",
                "cooking": lk_cooking},
    "cer": {"household size": lambda h: band(people(h), (1, 2, 4), ("1", "2", "3-4", "5+")),
            "dwelling": lambda h: h.dwelling.type or "unknown",
            "chief earner": cer_work,
            "space heating": cer_heating,
            "electric water heating": lambda h: "yes" if any(w.startswith("electric") for w in h.systems.water_heating) else "no"},
    "ceew": {"district": lambda h: h.region},
    "precon": {"household size": lambda h: band(people(h), (5, 7), ("<=5", "6-7", "8+")),
               "plot": lambda h: band(h.meta.get("plot_marla"), (5, 10), ("<=5 marla", "5-10 marla", ">10 marla")),
               "electric heating": lambda h: "yes" if h.systems.space_heating else "no"},
    "minigrid_ke": {"site": lambda h: h.region, "settlement": lambda h: h.meta.get("kind"),
                    "tariff": lambda h: h.meta.get("tariff") or "unknown",
                    "household size": lambda h: band(people(h), (3, 6), ("1-3", "4-6", "7+")),
                    "customer gender": lambda h: h.meta.get("gender") or "unknown"},
    "minigrid_ng": {"site": lambda h: h.region,
                    "meter rating": lambda h: {"SM16R": "16 A"}.get(h.meta.get("meter_model"),
                                                                    "60 A" if str(h.meta.get("meter_model", "")).startswith("SM60") else "other")},
    "ideal": {"area": lambda h: "Edinburgh" if h.region == "Edinburgh" else "Lothians",
              "dwelling": lambda h: h.dwelling.type or "unknown", "household size": size4,
              "income (equivalised)": lambda h: h.meta.get("equivalised_income") or "missing",
              "built": ideal_era},
    "goiener": {"province": lambda h: h.region if h.region in ("Gipuzkoa", "Bizkaia", "Navarra", "Araba/Alava") else "other",
                "contracted power": es_power, "tariff": es_tariff},
    "camsl": {"dwelling": lambda h: h.dwelling.type or "unknown", "household size": size4,
              "trial group": lambda h: "time-of-use trial" if h.meta.get("tou_user") else "control"},
    "ecd_uy": {"climate stratum": lambda h: UY_STRATUM.get(h.region, "unknown"), "tariff": uy_tariff,
               "contracted power": lambda h: band(h.meta.get("power_kw"), (3.3, 5.5), ("<=3.3 kW", "3.4-5.5 kW", ">5.5 kW"))},
    "delm_za": {"site": lambda h: h.region, "income group (site)": lambda h: parts.ZA_SITE_GROUP.get(h.region, "low"),
                "province": lambda h: h.meta.get("province"), "study years": za_era},
}
UNIT = {"delm_za": lambda h: h.meta["recorder"]}


def rank(dataset, key):
    return hashlib.sha256(f"{SALT}:{dataset}:{key}".encode()).hexdigest()


def select(dataset):
    """[[home, season]] in the order they were picked."""
    held_out, households = set(split.load(dataset)["test"]), H.households(dataset)
    kinds = defaultdict(set)
    for t in T.load(dataset).itertuples():
        if t.home in held_out:
            kinds[(t.home, t.season)].add(t.day_type)
    units = sorted(u for u, k in kinds.items() if k == {"weekday", "weekend"})
    level = {(h, s): {**{d: str(f(households[h])) for d, f in DIMENSIONS[dataset].items()}, "season": s} for h, s in units}
    one_unit_per_home = {h: (h, s) for h, s in reversed(units)}
    pool = {d: Counter(level[u][d] for u in one_unit_per_home.values()) for d in DIMENSIONS[dataset]}
    pool["season"] = Counter(s for _, s in units)
    target = {}
    for d, count in pool.items():
        weight = {lv: 1.0 if d == "season" else math.sqrt(k) for lv, k in count.items()}
        target[d] = {lv: HOMES * w / sum(weight.values()) for lv, w in weight.items()}
    meter = UNIT.get(dataset, lambda h: h.id)                   # homes that share a meter count as one
    order = sorted(units, key=lambda u: rank(dataset, f"{u[0]}|{u[1]}"))
    taken, used, picks = defaultdict(Counter), set(), []
    wanted = len(one_unit_per_home) if dataset in TAKE_ALL else HOMES
    while len(picks) < wanted:
        best, best_score = None, -math.inf
        for u in order:
            if meter(households[u[0]]) in used:
                continue
            score = sum((target[d][lv] - taken[d][lv]) / target[d][lv] for d, lv in level[u].items())
            if score > best_score + 1e-12:
                best, best_score = u, score
        if best is None:
            break
        picks.append(list(best))
        used.add(meter(households[best[0]]))
        for d, lv in level[best].items():
            taken[d][lv] += 1
    return picks


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("datasets", nargs="*", metavar="dataset", help="default: every prepared dataset")
    ap.add_argument("--write", action="store_true", help="replace configs/test_homes.json")
    a = ap.parse_args()
    path = CONFIGS / "test_homes.json"
    book, same = json.loads(path.read_text()), True
    for dataset in H.prepared(a.datasets):
        picks = select(dataset)
        equal = picks == book["datasets"].get(dataset)
        same &= equal
        print(f"{dataset:12s} {len(picks)} homes, " + ("the same as in" if equal else "DIFFERENT from") + " configs/test_homes.json", flush=True)
        book["datasets"][dataset] = picks
    if a.write:
        rows = lambda homes: ",\n".join("   " + json.dumps(h) for h in homes)  # noqa: E731
        path.write_text(f'{{\n "about": {json.dumps(book["about"])},\n "salt": {json.dumps(SALT)},\n "datasets": {{\n'
                        + ",\n".join(f'  "{d}": [\n{rows(homes)}\n  ]' for d, homes in book["datasets"].items()) + "\n }\n}\n")
    return 0 if same or a.write else 1


if __name__ == "__main__":
    sys.exit(main())
