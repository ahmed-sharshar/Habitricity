"""Common household format for every dataset.

A loader turns its source into Household records and an hourly table of measured kWh. Two rules:
- a device count is stored only if the source records it (0 included); a device the source never asked about is
  absent from `devices`, never set to 0;
- `facts` holds survey answers as short human-readable statements, the only household description the planner sees.
"""
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

# the words used in Systems
SPACE_HEATING = ("gas_boiler", "oil_boiler", "electric_storage", "electric_direct", "plugin_electric", "solid_fuel",
                 "heat_pump", "renewable", "other", "none")
WATER_HEATING = ("boiler", "gas_combi", "electric_immersion", "electric_geyser", "electric_instant",
                 "electric_shower_only", "gas", "oil", "solid_fuel", "solar", "other", "none")
COOKING = ("electric", "gas", "lpg", "oil", "solid_fuel", "biomass", "kerosene", "other")


class Member(BaseModel):
    id: str                                   # A1, A2 ... adults; C1 ... children under 15
    group: Literal["adult", "child", "unknown"] = "unknown"
    age_band: str | None = None               # as recorded, e.g. "26-35", "65+"
    work_status: str | None = None            # employee, self_employed, unemployed, retired, carer, student, ...
    note: str | None = None                   # e.g. "survey respondent", "highest earner"


class Dwelling(BaseModel):
    type: str | None = None                   # apartment, terraced, semi_detached, detached, bungalow, house, flat
    floor_area_m2: float | None = None
    rooms: int | None = None
    bedrooms: int | None = None
    year_built: int | None = None
    storeys: int | None = None


class Systems(BaseModel):
    space_heating: list[str] = Field(default_factory=list)    # every system reported
    water_heating: list[str] = Field(default_factory=list)
    cooking: list[str] = Field(default_factory=list)


class Household(BaseModel):
    id: str                                   # "<dataset>:<source id>"
    dataset: str
    source_id: str
    country: str
    region: str | None = None
    timezone: str
    latitude: float
    longitude: float
    device_region: Literal["UK", "IN", "MG", "JP", "UY", "ZA"]  # which device-library rows describe this dataset's appliance stock (MG: mini-grids)
    n_people: int | None = None
    members: list[Member] = Field(default_factory=list)
    dwelling: Dwelling = Field(default_factory=Dwelling)
    systems: Systems = Field(default_factory=Systems)
    devices: dict[str, int] = Field(default_factory=dict)    # recorded counts only
    light_points: int | None = None
    facts: list[str] = Field(default_factory=list)
    meta: dict = Field(default_factory=dict)  # dataset-specific fields not shown to the planner (e.g. tariff group)


# Fields a loader derives from the evaluation meters or payments (quality checks, kWh medians, outage shares, top-ups).
# They decide exclusions and fill loader reports, but no method may see them, so they are never written into
# households.jsonl: write_households moves them to meter_checks.jsonl beside it (one {"id", ...} line per household).
METER_KEYS = ("checks", "payments", "supply_off_share")


def write_households(households, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as handle, open(path.with_name("meter_checks.jsonl"), "w") as checks:
        for h in households:
            record = h.model_dump(mode="json")              # a copy: loaders may still read h.meta afterwards
            meter = {k: record["meta"].pop(k) for k in METER_KEYS if k in record["meta"]}
            handle.write(json.dumps(record) + "\n")
            if meter:
                checks.write(json.dumps({"id": h.id, **meter}) + "\n")


def read_households(path):
    with open(path) as handle:
        return [Household.model_validate(json.loads(line)) for line in handle if line.strip()]
