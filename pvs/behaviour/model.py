"""The behaviour model: what the LLM writes about one household. It never contains energy or power.

A model is stochastic: times are windows, uses have probabilities or weekly frequencies. The sampler turns it into as
many concrete days as needed, so every method can be scored on the same number of days.

Times are local clock time "HH:MM"; "24:00" is the end of the day. A window [a, b] means "uniformly between a and b".
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
WEEKDAYS = DAYS[:5]
Day = Literal["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
State = Literal["asleep", "home", "away"]          # home = at home and awake
Anchor = Literal["wake", "leave", "return", "bedtime"]
WATER_USES = ("shower", "bath", "hot_water")       # handled by the hot-water model, not the device library


def minutes(text):
    """'HH:MM' -> minutes after midnight (0-1440)."""
    h, m = text.split(":")
    value = int(h) * 60 + int(m)
    if not (len(text) == 5 and 0 <= int(m) < 60 and 0 <= value <= 1440):
        raise ValueError(f"bad time {text!r}")
    return value


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Window(Strict):
    """A time window; for an activity, a window whose earliest time is after its latest crosses midnight."""
    earliest: str
    latest: str

    @field_validator("earliest", "latest")
    @classmethod
    def _time(cls, v):
        minutes(v)
        return v


class Segment(Strict):
    state: State
    until: Window | Literal["24:00"] = Field(description="when this segment ends; the last segment ends at '24:00'")

    @field_validator("until", mode="before")
    @classmethod
    def _fixed_time(cls, v):
        """A plain 'HH:MM' end (not '24:00') is a fixed time: a window with no width."""
        if isinstance(v, str) and v != "24:00":
            return {"earliest": v, "latest": v}
        return v

    @field_validator("until")
    @classmethod
    def _midnight(cls, v):
        """'00:00' as the late end of a timeline window means midnight at the end of the day ('24:00')."""
        if isinstance(v, Window) and v.latest == "00:00" and v.earliest != "00:00":
            return Window(earliest=v.earliest, latest="24:00")
        return v


class DayPattern(Strict):
    name: str
    days: list[Day]
    weight: float = Field(gt=0, le=1, description="probability of this pattern on each of its days")
    timeline: list[Segment] = Field(min_length=1, description="consecutive segments from 00:00 to 24:00")


class MemberModel(Strict):
    id: str
    persona: str = Field(description="who this person is, as the planner imagines them (age, work, routine)")
    patterns: list[DayPattern] = Field(min_length=1)


class Timing(Strict):
    window: Window | None = None
    anchor: Anchor | None = None
    anchor_member: str | None = Field(None, description="whose wake/leave/return/bedtime; default the actor")
    offset_min: tuple[int, int] | None = Field(None, description="minutes after the anchor (negative = before)")


class Condition(Strict):
    outdoor_above_c: float | None = None
    outdoor_below_c: float | None = None


class Activity(Strict):
    name: str
    device: str = Field(description="device key from the household's device list, or 'shower', 'bath', 'hot_water'")
    actor: str = Field(description="member id, 'any_adult' or 'any'")
    days: list[Day] = Field(default_factory=lambda: list(DAYS))
    mode: Literal["event", "while_present"] = Field(
        "event", description="event: one use at a sampled time; while_present: on whenever its people are present "
                             "inside the timing window (fans, coolers, air conditioners, heaters)")
    probability: float | None = Field(None, ge=0, le=1, description="chance of the event on each of its days")
    per_week: tuple[float, float] | None = Field(None, description="uses per week, a range (alternative to probability)")
    timing: Timing
    duration_min: tuple[int, int] | None = Field(None, description="minutes per use, a range (not for fixed-cycle devices)")
    units: int = Field(1, ge=1, description="how many units of the device run at once: one integer, not a range")
    delay_start: bool = Field(False, description="wet appliances only: timer start, the actor may be out or asleep")
    presence: Literal["anyone_home", "anyone_awake", "actor_home", "actor_asleep"] = Field(
        "anyone_awake", description="while_present: who must be there (anyone_home includes people asleep). For an event, "
                                    "'anyone_home' marks an unattended use that needs only someone at home, asleep allowed "
                                    "(e.g. charging overnight); otherwise the actor must be at home and awake")
    condition: Condition | None = None
    setpoint_c: float | None = Field(None, description="air conditioner only: thermostat set point")
    shower_type: Literal["electric", "pumped", "mixer"] | None = Field(None, description="showers only")
    litres: tuple[float, float] | None = Field(None, description="hot_water only: litres at about 40 C per use")

    @model_validator(mode="before")
    @classmethod
    def _presence_as_actor(cls, data):
        """A presence word written as the actor means: anyone, with that presence."""
        if isinstance(data, dict) and data.get("actor") in ("anyone_home", "anyone_awake") and "presence" not in data:
            data = {**data, "actor": "any", "presence": data["actor"]}
        return data


class HeatingPeriod(Strict):
    days: list[Day] = Field(default_factory=lambda: list(DAYS))
    start: Window
    end: Window
    setpoint_c: float


class Heating(Strict):
    periods: list[HeatingPeriod] = Field(default_factory=list)
    used_when_daily_mean_below_c: float = Field(15.0, description="no space heating on warmer days")


class WaterHeaterPeriod(Strict):
    days: list[Day] = Field(default_factory=lambda: list(DAYS))
    start: Window
    end: Window
    probability: float = Field(1.0, ge=0, le=1)


class HotWater(Strict):
    electric_heater_always_on: bool = Field(False, description="immersion or geyser left on, kept hot by its thermostat")
    electric_heater_periods: list[WaterHeaterPeriod] = Field(default_factory=list)
    boiler_periods: list[WaterHeaterPeriod] = Field(default_factory=list, description="boiler hot-water timer")


class Lighting(Strict):
    lights_per_awake_person: tuple[float, float] = Field(description="lights on per person awake at home after dark")
    light_points: int | None = Field(None, description="only when the survey did not record them")
    lamp_mix: dict[str, float] | None = Field(None, description="share of each lamp type (led, cfl, incandescent, "
                                                                 "halogen, tube) when the survey did not record it")
    night_lights: int = Field(0, ge=0, description="lights left on all night, dusk to dawn, whoever is awake: security, "
                                                   "outside or night lights (prompt v3)")


class DeclaredSystems(Strict):
    """Heating and hot-water systems the planner decides when the survey recorded none (prompt v3)."""
    space_heating: list[Literal["gas_boiler", "oil_boiler", "electric_storage", "electric_direct", "heat_pump",
                                "solid_fuel", "none"]] = Field(default_factory=list)
    water_heating: list[Literal["gas_combi", "boiler", "electric_instant", "electric_storage", "none"]] = Field(
        default_factory=list)


class BehaviourModel(Strict):
    household_id: str
    notes: str = Field("", description="the planner's reading of the household, in a few sentences")
    ownership: dict[str, int] = Field(default_factory=dict,
                                      description="counts of devices the survey did not record, from the device menu")
    members: list[MemberModel]
    activities: list[Activity]
    heating: Heating = Field(default_factory=Heating)
    hot_water: HotWater = Field(default_factory=HotWater)
    lighting: Lighting
    systems: DeclaredSystems | None = Field(None, description="only when the survey recorded no space- or water-heating "
                                                              "system: the systems this home most likely has (prompt v3)")


ACTOR_ASLEEP_NOTE = ("; 'actor_asleep' (while_present only, actor a member id): on while that member is asleep at home, "
                     "e.g. the fan or air conditioner of the room the member sleeps in; it goes off when the member gets up")


def json_schema():
    """The answer schema shown to the planner.

    Class docstrings and field descriptions above are part of the prompt: changing one changes every request. This holds
    for the label "(prompt v3)" too. It has no meaning, but it was in the prompt of the paper's runs, so it stays."""
    schema = BehaviourModel.model_json_schema()
    schema["$defs"]["Activity"]["properties"]["presence"]["description"] += ACTOR_ASLEEP_NOTE
    return schema


def effective_household(household, model):
    """The household with the systems the planner declared, where the survey recorded none."""
    declared = getattr(model, "systems", None)
    if declared is None:
        return household
    from pvs.data.schema import Systems
    rec = household.systems
    space = rec.space_heating or [x for x in declared.space_heating if x != "none"]
    water_ = rec.water_heating or [x for x in declared.water_heating if x != "none"]
    if space == rec.space_heating and water_ == rec.water_heating:
        return household
    return household.model_copy(update={"systems": Systems(space_heating=space, water_heating=water_, cooking=rec.cooking)})
