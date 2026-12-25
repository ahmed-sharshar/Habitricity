"""LoadProfileGenerator (LPG) as published: desire-driven agents of predefined households (Pflugradt et al. 2022,
"LoadProfileGenerator: An agent-based behavior simulation for generating residential load profiles", JOSS 7(71) 3574,
https://doi.org/10.21105/joss.03574; Pflugradt & Muntwyler 2017, Energy Procedia 122, 655-660), engine LPG 11.0.0 for
Linux (SimEngine2, MIT licence, https://github.com/FZJ-IEK3-VSA/LoadProfileGenerator) run through FZJ's own Python
bindings (pyloadprofilegenerator 0.2.0). LPG computes the electricity itself from its own device database; our engine is
not used.

As published, LPG offers predefined household templates (CHR01-CHR63, German households) rather than a description of
an arbitrary home, so each home gets the template nearest to its recorded roster by a fixed rule (template()): adults,
children, seniors (65+ or a retired chief earner), adults without work, an adult at home by day (CER day_adults). Homes
without a recorded roster use the typical roster of pvs/data/assumed.py (as every method). Everything else is LPG's
default, as in its own example (examples/single_household.py): house type HT20 (single-family house, no heating or
cooling), default geographic location and calendar, energy intensity Random, 1-minute resolution, and the household's
electricity (Electricity_HH1; the separate house-level channel belongs to the house type).
Each evaluation date is one LPG run from the day before (warm-up, dropped; none on 1 January) to the date, repeated
with K = parts.DAYS_PER_DATE random seeds, as the engine draws 8 days per date.
"""
import shutil
import zlib
from datetime import timedelta
from pathlib import Path

from pvs.data import assumed

H = "pylpg.lpgdata.Households"


def _counts(household):
    h = assumed.complete(household, devices=False)
    kids = sum(m.group == "child" for m in h.members)
    adults = [m for m in h.members if m.group != "child"]
    seniors = sum(1 for m in adults if (getattr(m, "age", None) or 0) >= 65)
    job = household.meta.get("employment_chief_earner")
    if job == "retired":
        seniors = max(seniors, min(2, len(adults)))
    jobless = job in ("unemployed", "carer")
    at_home = (household.meta.get("day_adults") or 0) > 0
    return len(adults) or 2, kids, seniors, jobless, at_home


def template(household):
    """The LPG predefined household nearest to the home (attribute name in pylpg.lpgdata.Households)."""
    adults, kids, seniors, jobless, at_home = _counts(household)
    if adults >= 3:
        return "CHR15_Multigenerational_Home_working_couple_2_children_2_seniors" if kids else \
            "CHR14_3_adults_Couple_30_64_years_both_at_work_Senior_at_home"
    if adults == 1:
        if kids:
            return {1: "CHR22_Single_woman_1_child_with_work", 2: "CHR08_Single_woman_2_children_with_work"}.get(
                kids, "CHR50_Single_woman_with_3_children_without_work")
        if seniors:
            return "CHR31_Single_Retired_Woman"
        return "CHR36_Single_woman_30_64_years_without_work" if jobless else "CHR07_Single_with_work"
    if kids:                                                # two adults with children
        if jobless:
            return {1: "CHR49_Family_with_1_child_without_work", 2: "CHR48_Family_with_2_children_without_work"}.get(
                kids, "CHR59_Family_3_children_parents_without_work")
        if at_home:
            return {1: "CHR45_Family_with_1_child_1_at_work_1_at_home",
                    2: "CHR44_Family_with_2_children_1_at_work_1_at_home"}.get(kids, "CHR20_one_at_work_one_work_home_3_children")
        return {1: "CHR03_Family_1_child_both_at_work", 2: "CHR27_Family_both_at_work_2_children"}.get(
            kids, "CHR41_Family_with_3_children_both_at_work")
    if seniors:
        return "CHR16_Couple_over_65_years"
    if jobless:
        return "CHR40_Couple_30_64_years_without_work"
    return "CHR04_Couple_30_64_years_1_at_work_1_at_home" if at_home else "CHR01_Couple_both_at_Work"


def install(workdir):
    """The first use of pyloadprofilegenerator downloads the LPG program into the package. Done once, before parallel
    runs, which would otherwise disturb each other's installation."""
    from pylpg.lpg_execution import LPGExecutor
    LPGExecutor(1, True, working_directory=Path(workdir))


def run_day(household, day, seed, workdir):
    """One LPG run ending on `day`: the day's electricity, kWh per minute (1440 values)."""
    from pylpg import lpgdata
    from pylpg.lpg_execution import LPGExecutor
    from pylpg.lpgpythonbindings import (EnergyIntensityType, HouseholdData, HouseholdDataSpecificationType,
                                         HouseholdNameSpecification)
    start = day - timedelta(days=1) if day.timetuple().tm_yday > 1 else day
    workdir = Path(workdir)
    lpe = LPGExecutor(1, True, working_directory=workdir)
    request = lpe.make_default_lpg_settings(day.year)
    request.CalcSpec.RandomSeed = int(seed)
    request.House.HouseTypeCode = lpgdata.HouseTypes.HT20_Single_Family_House_no_heating_cooling
    ref = getattr(lpgdata.Households, template(household))
    request.House.Households.append(HouseholdData(None, None, HouseholdNameSpecification(ref), "hhid", "hhname", None,
                                                  None, None, None, HouseholdDataSpecificationType.ByHouseholdName))
    request.CalcSpec.set_StartDate(start.isoformat())
    request.CalcSpec.set_EndDate(day.isoformat())
    request.CalcSpec.EnergyIntensityType = EnergyIntensityType.Random      # the defaults of execute_lpg_single_household
    request.CalcSpec.GeographicLocation = None
    request.CalcSpec.ExternalTimeResolution = "00:01:00"
    (lpe.calculation_directory / "calcspec.json").write_text(request.to_json(indent=4))
    lpe.execute_lpg_binaries()
    df = lpe.read_all_json_results_in_directory()
    e = df["Electricity_HH1"]
    out = e[e.index.date == day].to_numpy(float)
    shutil.rmtree(lpe.calculation_directory, ignore_errors=True)
    if len(out) != 1440:
        raise RuntimeError(f"LPG returned {len(out)} minutes for {day}")
    return out


def seed_of(home, day, k):
    return zlib.crc32(f"lpg|{home}|{day.isoformat()}|{k}".encode()) % 2**31
