"""Planner: one LLM writes a household's behaviour model for one season; code verifies it; the LLM repairs it.

The prompt holds the household's survey facts, roster, systems and recorded devices, the country card, the device menu,
the calendar and a summary of the season's weather. No meter data reaches the LLM. The violations, tokens and cost of
every round are kept in the plan's trace; the prompts and replies are in the LLM cache (pvs/agents/llm.py).
"""
import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from string import Template

import numpy as np

from pvs import context, devices as D
from pvs.behaviour import verify as V
from pvs.behaviour.model import json_schema

PROMPTS = Path(__file__).resolve().parent / "prompts"
HIDDEN_KEYS = {"led_lamp", "cfl_lamp", "incandescent_lamp", "halogen_lamp", "tube_lamp", "gas_boiler_aux", "storage_heater",
               "ceiling_light_led", "ceiling_light_fluorescent",    # JP lamps, read through the lamp mix
               "floor_heating_aux"}                                 # JP auxiliary the engine does not drive
# devices that a region's homes do not have and that would reach its menu only through the library's fallback rows; geyser
# and immersion_heater are one product in Uruguay and South Africa, so only one of the two keys is shown
SOUTH_ASIAN = {"air_cooler", "mixer_grinder", "inverter_ups", "drinking_water_heater", "pumped_shower"}
HIDDEN_IN_REGION = {"JP": SOUTH_ASIAN | {"geyser", "electric_shower", "instant_water_heater", "storage_heater"},
                    "UY": SOUTH_ASIAN | {"rice_cooker", "immersion_heater"},
                    "ZA": SOUTH_ASIAN | {"electric_shower", "instant_water_heater", "immersion_heater", "induction_cooker"}}

BEHAVIOUR_RULES = {"D1", "Q1", "Q2"}        # plausibility checks on sampled days; every other error makes a model unusable
TRUNCATED = ("your answer was cut off at the length limit before the JSON ended, so none of it could be read. Write the "
             "complete model again, more compactly: merge patterns and activities that are alike (one activity with "
             "several days or per_week instead of one per day), use anchors instead of repeating windows, and keep notes "
             "to two sentences")


@dataclass
class PlannerConfig:
    model: str = "qwen3.8-27b"
    temperature: float = 1.0
    max_tokens: int = 64000
    seed: int = 20261127                     # round r of a conversation is sampled with seed + r
    repair_rounds: int = 3                   # repair rounds after the first reply
    extra: dict = field(default_factory=dict)   # further request fields, e.g. reasoning_effort, top_k
    card: bool = True                        # show the country card (pvs/context)
    card_drop_p: bool = False                # leave out card facts from surveys that may include the evaluation homes
    no_facts: bool = False                   # plan and verify on withheld(household), without the survey answers
    no_verify: bool = False                  # keep the first reply, parsed and corrected, whatever the rules say


@dataclass
class PlanResult:
    household_id: str
    season: str
    model: object = None                     # BehaviourModel when accepted
    status: str = "rejected"                 # accepted | accepted_with_violations | rejected
    rounds: int = 0
    violations: list = field(default_factory=list)
    trace: list = field(default_factory=list)
    cost_usd: float = 0.0
    card: dict = None                        # the country card the prompt held (sha256, drop_p, text)


def _strip_comments(text):
    """Remove // and /* */ comments and trailing commas outside JSON strings (some models add them)."""
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
            out.append(c)
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        else:
            out.append(c)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def extract_json(text):
    """The JSON object in a reply: inside a code fence if there is one, from the first '{' to the last '}', with
    comments and trailing commas removed."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    start, end = text.find("{"), text.rfind("}")
    text = text[start:end + 1] if start >= 0 and end > start else text
    return _strip_comments(text)


def weather_summary(weather_days):
    means = np.array([w.daily_mean_c for w in weather_days])
    temps = np.concatenate([w.temperature_c for w in weather_days])
    ghi = np.mean([w.ghi_wm2 for w in weather_days], axis=0)
    light = np.flatnonzero(ghi >= 60)
    on, off = (f"{int(light[0]):02d}:00", f"{int(light[-1]) + 1:02d}:00") if len(light) else ("00:00", "00:00")
    text = (f"daily mean outdoor temperature {means.min():.0f}-{means.max():.0f} C (average {means.mean():.0f} C); "
            f"hourly range {temps.min():.0f} to {temps.max():.0f} C")
    return text, on, off


def season_months(dataset, season):
    """The months of a season in the dataset's season table (pvs/evaluation/tasks.py), e.g. "Nov-Mar"."""
    from pvs.evaluation.tasks import SEASON_TABLE, SEASONS
    table = SEASONS.get(SEASON_TABLE.get(dataset), {})
    months = [m for m in range(1, 13) if table.get(m) == season]
    if not months:
        return season
    first = next(m for m in months if table[(m - 2) % 12 + 1] != season) if len(months) < 12 else 1
    last = (first + len(months) - 2) % 12 + 1
    name = lambda m: date(2000, m, 1).strftime("%b")  # noqa: E731
    return name(first) if first == last else f"{name(first)}-{name(last)}"


def prompt_variables(household, season, weather_days, years):
    region = household.device_region
    recorded = household.devices
    recorded_text = "\n".join(f"- {k}: {n}" for k, n in sorted(recorded.items())) or "- none"
    menu, limits = [], []
    for key, dev in D.catalogue(region).items():
        if key in HIDDEN_KEYS or key in HIDDEN_IN_REGION.get(region, ()):
            continue
        if key not in recorded:
            menu.append(f"- {key}: {dev.label}")
        if dev.mode in ("duration", "thermal") and dev.min_minutes is not None:
            limits.append(f"- {key}: {dev.min_minutes:.0f}-{dev.max_minutes:.0f}")
    roster = "\n".join(f"- {m.id}: {m.group}" + (f", age band {m.age_band}" if m.age_band else "") + (f" ({m.note})" if m.note else "")
                       for m in household.members)
    text, light_on, light_off = weather_summary(weather_days)
    lighting = []
    lighting.append(f"{household.light_points} light points recorded" if household.light_points else
                    "light points not recorded: give lighting.light_points")
    mix = household.meta.get("lamp_mix")
    lighting.append(f"lamp types recorded ({', '.join(f'{k} {v:.0%}' for k, v in mix.items())})" if mix else
                    "lamp types not recorded: give lighting.lamp_mix (led, cfl, incandescent, halogen, tube shares)")
    months = season_months(household.dataset, season)
    place = ", ".join(x for x in (household.region, household.country) if x)
    return {"household_id": household.id, "place": place, "season": season, "months": months, "years": years,
            "weather": text, "light_on": light_on, "light_off": light_off,
            "facts": "\n".join(f"- {f}" for f in household.facts), "roster": roster,
            "space_heating": ", ".join(household.systems.space_heating) or "not recorded",
            "water_heating": ", ".join(household.systems.water_heating) or "not recorded",
            "cooking": ", ".join(household.systems.cooking) or "not recorded",
            "recorded": recorded_text, "menu": "\n".join(menu), "limits": "\n".join(limits),
            "lighting": "; ".join(lighting), "schema": json.dumps(json_schema(), separators=(",", ":"))}


MENU_LINE = "Device menu for devices the survey did not record"


def prompt_file(name):
    return (PROMPTS / name).read_text()


def with_card(user, text):
    """The user prompt with the country card inserted before the device menu (unchanged when the card is empty)."""
    if not text:
        return user
    block = Template(prompt_file("card_block.txt")).substitute(card=text)
    head, sep, tail = user.partition(MENU_LINE)
    assert sep, "user.txt lost its device-menu line"
    return f"{head}{block}\n{sep}{tail}"


WITHHELD = "none given: only the place, the roster, the season and its weather are known"   # the only survey-fact line


def withheld(household, kept=()):
    """The household without its survey answers: place, time zone, device region and roster stay; facts (except `kept`, the
    note on a typical roster), recorded devices, systems, dwelling, light points and every meta field are dropped. Prompt
    and verifier both read this household, so no repair message can carry a withheld fact back to the planner. The engine
    still simulates the plan on the real household."""
    from pvs.data.schema import Dwelling, Systems
    return household.model_copy(deep=True, update={
        "facts": [WITHHELD, *kept], "devices": {}, "systems": Systems(), "dwelling": Dwelling(), "light_points": None,
        "meta": {k: v for k, v in household.meta.items() if k == "assumed_roster"}})


def card_text(household, season, dates, config, card_of=None):
    """The card for a plan. card_of = (household, season, dates) of another home gives that home's card instead (the
    ablation "card of another country")."""
    if not config.card or not dates:
        return ""
    return context.card(*(card_of or (household, season, dates)), config.card_drop_p)


def first_messages(household, season, weather_days, years, config, dates=None, card_of=None):
    """The messages of the first round: system and user prompt, with the card."""
    user = Template(prompt_file("user.txt")).substitute(
        prompt_variables(household, season, weather_days, years))
    user = with_card(user, card_text(household, season, dates, config, card_of))
    return [{"role": "system", "content": prompt_file("system.txt")}, {"role": "user", "content": user}]


def plan(household, season, weather_days, years, llm, config, dates=None, card_of=None):
    """Plan, verify and repair. The household is the one the planner and the verifier may see (see withheld).

    A model without errors is accepted. When no round reaches that, the best usable round is kept: it runs in the engine
    and matches every recorded survey fact, and only checks on sampled days remain (accepted_with_violations). With
    config.no_verify there is one round: a reply that parses is corrected and kept whatever the rules say, and its
    violations are only recorded."""
    messages = first_messages(household, season, weather_days, years, config, dates, card_of)
    result = PlanResult(household.id, season)
    if config.card:
        result.card = {"sha256": context.digest((card_of or (household,))[0]), "drop_p": config.card_drop_p,
                       "text": card_text(household, season, dates, config, card_of)}
    best = None                                  # (errors, -round, model, violations): the best usable model so far
    for round_ in range(config.repair_rounds + 1):
        reply = llm.chat(config.model, messages, temperature=config.temperature, max_tokens=config.max_tokens,
                         seed=config.seed + round_, extra=config.extra or None)
        result.cost_usd += reply.cost_usd
        result.rounds = round_ + 1
        model, violations = V.parse(extract_json(reply.text))
        if model is None and reply.finish_reason == "length":
            violations = [V.Violation("S0", TRUNCATED)]
        wrong_id = model is not None and model.household_id != household.id
        if wrong_id and not config.no_verify:
            violations = [V.Violation("S2", f"household_id must be {household.id!r}")]
            model = None
        if model is not None:
            try:
                model, notes = V.correct(household, model)
                violations = notes + V.verify(household, model, weather=weather_days)
            except Exception as e:  # noqa: BLE001 -- only an unverified model (no_verify) can get here; otherwise re-raised
                if not config.no_verify:
                    raise
                model, violations = None, [V.Violation("V0", f"the verifier could not run on this model: {type(e).__name__}: {e}")]
            if wrong_id:      # no_verify: a mistyped id (e.g. "ID3731") is a label nothing simulates; recorded, not fatal
                violations = [V.Violation("S2", f"household_id must be {household.id!r}")] + violations
        errors = [v for v in violations if v.severity == "error"]
        result.trace.append({"round": round_, "served_model": reply.served_model, "tokens": [reply.input_tokens, reply.output_tokens],
                             "cost_usd": reply.cost_usd, "finish_reason": reply.finish_reason, "cached": reply.cached,
                             "errors": [str(v) for v in errors], "warnings": [str(v) for v in violations if v.severity != "error"]})
        if config.no_verify:                     # no verifier: the first reply decides, errors stay in the record only
            result.violations = violations
            if model is not None:
                result.model, result.status = model, ("accepted_with_violations" if errors else "accepted")
            return result
        if model is not None and not errors:
            result.model, result.status, result.violations = model, "accepted", violations
            return result
        if model is not None and {v.code for v in errors} <= BEHAVIOUR_RULES and (best is None or (len(errors), -round_) < best[:2]):
            best = (len(errors), -round_, model, violations)
        result.violations = violations
        messages = messages + [{"role": "assistant", "content": reply.text},
                               {"role": "user", "content": Template(prompt_file("repair.txt")).substitute(
                                   violations="\n".join(f"- {v}" for v in errors[:30]))}]
    if best is not None:
        # no round passed every check: keep the best usable round. It runs in the engine and matches every recorded
        # survey fact; only behaviour checks on sampled days remain, and they stay in the record
        result.model, result.status, result.violations = best[2], "accepted_with_violations", best[3]
    return result
