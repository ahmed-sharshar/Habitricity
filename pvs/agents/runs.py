"""Plan runs: one behaviour model per home, for every home of a dataset. The runs are defined in configs/plans.json.

A plan is written on the weather of the simulated dates of the home's two tasks and saved as one JSON file with its
status, the verifier's messages and the token counts of every round:

    outputs/plans/<run>/<dataset>/<home>.json

status: "accepted" (passed every check), "accepted_with_violations" (no round passed every check; the best one that the
engine can run and that matches every recorded survey fact), "rejected" (no usable round) or "failed" (no reply, or an
unverified model that the engine cannot run). A home without a usable plan stays in the evaluation: it is simulated
with the survey rules.
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from pvs.agents import planner as P
from pvs.agents.llm import LLM, BillingError, BudgetExceeded, MockLLM, ServedModelMismatch
from pvs.evaluation import homes as H, simulate, tasks as T
from pvs.paths import CONFIGS, OUTPUTS, save

PLANS = OUTPUTS / "plans"
USABLE = ("accepted", "accepted_with_violations")
FINISHED = (*USABLE, "rejected")
# "The card of another country": each dataset gets the cards of the next one in this fixed cycle. No dataset gets a card
# of its own region. Ireland has no card.
OTHER_COUNTRY = {"emarc": "camsl", "camsl": "ceew", "ceew": "ideal", "ideal": "minigrid_ke", "minigrid_ke": "goiener",
                 "goiener": "precon", "precon": "ecd_uy", "ecd_uy": "minigrid_ng", "minigrid_ng": "reconsl",
                 "reconsl": "delm_za", "delm_za": "emarc"}


def definitions():
    return json.loads((CONFIGS / "plans.json").read_text())["runs"]


def settings(run):
    """(provider, PlannerConfig, run definition) of a run in configs/plans.json."""
    book = json.loads((CONFIGS / "plans.json").read_text())
    spec = book["runs"][run]
    planner = book["planners"][spec["planner"]]
    config = P.PlannerConfig(model=planner["model"], temperature=spec.get("temperature", planner["temperature"]),
                             max_tokens=spec.get("max_tokens", planner["max_tokens"]),
                             extra={**planner["extra"], **spec.get("extra", {})})
    config.seed += spec.get("seed_offset", 0)
    for option in ("card", "card_drop_p", "no_facts", "no_verify", "repair_rounds"):
        if option in spec:
            setattr(config, option, spec[option])
    if config.no_verify:
        config.repair_rounds = 0                # without a verifier there is nothing to repair
    return planner["provider"], config, spec


def plan_file(run, dataset, home):
    return PLANS / run / dataset / f"{home.replace(':', '_')}.json"


def seen_by_planner(household, no_facts=False):
    """The household the planner and the verifier see: with its typical roster if none is recorded and, with no_facts,
    without any survey answer."""
    full = H.with_roster(household)
    return P.withheld(full, kept=full.facts[len(household.facts):]) if no_facts else full


def planned_dates(tasks):
    return sorted({date.fromisoformat(d) for t in tasks for d in t["sim_dates"]})


def cards_of_another_country(dataset, items):
    """{home: (household, season, dates)}: the home of another country whose card each home gets instead of its own."""
    if dataset not in OTHER_COUNTRY:
        return {}
    source = OTHER_COUNTRY[dataset]
    found = H.households(source)
    donors = [(H.with_roster(found[home]), season, planned_dates(tasks)) for home, season, tasks in H.test_homes(source)]
    return {home: donors[k % len(donors)] for k, (home, _, _) in enumerate(items)}


def request(household, season, tasks, config):
    """The arguments of planner.plan and planner.first_messages for one home."""
    dates = planned_dates(tasks)
    weather = T.weather_for(H.with_roster(household), dates)
    first, last = dates[0].year, dates[-1].year
    return (seen_by_planner(household, config.no_facts), season, [weather[d] for d in dates],
            str(first) if first == last else f"{first}-{last}"), dates


def _check_in_engine(household, model, tasks):
    """An unverified model must run on every date of both tasks, and in the simulation that is scored, before it is kept."""
    for task in tasks:
        for n in (simulate.DATES_PER_TASK, len(task["sim_dates"])):
            simulate.mean_day(household, "ours", task, simulate.dates_of(task, n), model)


def plan_home(run, dataset, item, household, llm, config, card_of=None):
    home, season, tasks = item
    path = plan_file(run, dataset, home)
    if path.exists():
        saved = json.loads(path.read_text())
        if saved["status"] in FINISHED:
            return saved
    start = time.time()
    arguments, dates = request(household, season, tasks, config)
    record = {"home": home, "season": season, "run": run, "model_name": config.model}
    try:
        result = P.plan(*arguments, llm, config, dates=dates, card_of=card_of)
        status, error = result.status, None
        if config.no_verify and result.model is not None:
            try:
                _check_in_engine(household, result.model, tasks)
            except Exception as e:              # whatever an unverified model breaks in the engine, the home fails
                status, error = "failed", f"the engine cannot run this model: {type(e).__name__}: {e}"
        record |= {"status": status, "error": error, "rounds": result.rounds, "cost_usd": round(result.cost_usd, 5),
                   "seconds": round(time.time() - start, 1), "card": result.card, "trace": result.trace,
                   "violations": [str(v) for v in result.violations],
                   "model": result.model.model_dump() if result.model and status in USABLE else None}
    except (BudgetExceeded, BillingError, ServedModelMismatch) as e:        # these end the run: nothing is saved
        return {**record, "status": "not run", "error": f"{type(e).__name__}: {e}"}
    except RuntimeError as e:                                               # no reply: planned again by the next call
        record |= {"status": "failed", "error": f"{type(e).__name__}: {e}"}
    save(path, json.dumps(record, indent=1))
    return record


def mock_planner(households, config):
    """An offline planner for dry runs: it answers with the survey-rules model of the household in the prompt."""
    from pvs.baselines import survey

    def respond(messages):
        home = messages[1]["content"].split("Household:")[1].split("\n")[0].strip()
        return survey.model(seen_by_planner(households[home], config.no_facts)).model_dump_json()
    return MockLLM(respond)


def make(run, datasets, limit=None, workers=24, budget=0.0, mock=False):
    """Plan every home of a run that has no finished plan yet. Returns {status: number of homes}."""
    provider, config, spec = settings(run)
    group, name = spec.get("homes", "test"), f"mock_{run}" if mock else run
    jobs, households = [], {}
    for dataset in datasets:
        items = H.chosen(dataset, group)
        found = H.households(dataset)
        households |= {home: found[home] for home, _, _ in items}
        cards = cards_of_another_country(dataset, items) if spec.get("card_from") else {}
        jobs += [(dataset, item, cards.get(item[0])) for item in items[:limit]]
    llm = mock_planner(households, config) if mock else LLM(provider=provider, budget_usd=budget)
    counts = {}
    with ThreadPoolExecutor(workers) as pool:
        records = pool.map(lambda j: plan_home(name, j[0], j[1], households[j[1][0]], llm, config, j[2]), jobs)
        for n, record in enumerate(records, start=1):
            counts[record["status"]] = counts.get(record["status"], 0) + 1
            print(f"[{n}/{len(jobs)}] {record['home']}: {record['status']}" + (f" ({record['error']})" if record.get("error") else ""),
                  flush=True)
    print(f"{name}: {counts}, {llm.calls} calls, ${llm.spent_usd:.2f}", flush=True)
    return counts
