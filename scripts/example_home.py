"""One invented home from plan to load profile (examples/household.json). Needs no dataset: a check of your installation,
your Qwen server or your API key.

    python scripts/example_home.py                              # survey rules instead of an LLM: free, a few seconds
    python scripts/example_home.py --planner qwen               # your Qwen server
    python scripts/example_home.py --planner claude --budget 5  # Claude through DeepInfra, stops before 5 USD are spent

Writes the behaviour model to outputs/example/<planner>.json and prints the mean simulated day.
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pvs.agents import planner as P, runs  # noqa: E402
from pvs.agents.llm import LLM, MockLLM  # noqa: E402
from pvs.baselines import survey  # noqa: E402
from pvs.behaviour.sampler import Sampler  # noqa: E402
from pvs.data.schema import Household  # noqa: E402
from pvs.engine import simulate as S  # noqa: E402
from pvs.paths import OUTPUTS  # noqa: E402

RUN = {"qwen": "qwen_main", "claude": "claude_main", "survey": "qwen_main"}


def load():
    """(household, season, dates, weather of each date) of the example."""
    e = json.loads((ROOT / "examples" / "household.json").read_text())
    temperature, sunshine = np.array(e["temperature_c"], float), np.array(e["sunshine_wm2"], float)
    weather = S.DayWeather(temperature, sunshine, float(temperature.mean()), 28.0)
    dates = [date.fromisoformat(d) for d in e["dates"]]
    return Household.model_validate(e["household"]), e["season"], dates, [weather] * len(dates)


def simulate(household, model, dates, weather, days_per_date=8, seed=0):
    """Mean hourly kWh by end use."""
    rng, sampler, hours = np.random.default_rng(seed), Sampler(household, model), []
    for d, w in zip(dates, weather):
        for _ in range(days_per_date):
            day = sampler.day(d, rng, w.temperature_c, w.daily_mean_c)
            hours.append(S.hourly_kwh(S.simulate_day(household, model, day, w, rng)))
    return {use: np.mean([h[use] for h in hours], axis=0) for use in hours[0]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--planner", choices=RUN, default="survey")
    ap.add_argument("--budget", type=float, default=0.0, help="most USD that paid calls may cost (default 0: none)")
    a = ap.parse_args()
    household, season, dates, weather = load()
    provider, config, _ = runs.settings(RUN[a.planner])
    llm = (MockLLM(lambda messages: survey.model(household).model_dump_json()) if a.planner == "survey" else
           LLM(provider=provider, budget_usd=a.budget))
    try:
        result = P.plan(household, season, weather, str(dates[0].year), llm, config, dates=dates)
    except RuntimeError as e:
        print(f"no reply: {e}")
        return 1
    print(f"plan: {result.status} after {result.rounds} round(s), ${result.cost_usd:.2f}")
    if result.model is None:
        print("\n".join(str(v) for v in result.violations))
        return 1
    path = OUTPUTS / "example" / f"{a.planner}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result.model.model_dump(), indent=1))
    kwh = simulate(household, result.model, dates, weather)
    print(f"behaviour model: {path}\n\nhour    kWh")
    for hour, value in enumerate(kwh["total"]):
        print(f"{hour:02d}:00  {value:.2f}  {'#' * round(40 * value / kwh['total'].max())}")
    print(f"\n{kwh['total'].sum():.1f} kWh a day")
    for use, value in sorted(kwh.items(), key=lambda u: -u[1].sum()):
        if not use.startswith("total") and value.sum() > 0:
            print(f"  {use:22s} {value.sum():5.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
