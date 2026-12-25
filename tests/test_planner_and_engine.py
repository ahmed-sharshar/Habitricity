"""The method on the invented home of examples/household.json: prompt, verifier, repair loop, sampler and engine."""
import copy
import json
import re

import numpy as np
import pytest
from example_home import load, simulate

from pvs import context
from pvs.agents import planner as P
from pvs.agents.llm import LLM, MockLLM
from pvs.baselines import survey
from pvs.behaviour import verify as V

HOUSEHOLD, SEASON, DATES, WEATHER = load()
GOOD = survey.model(HOUSEHOLD).model_dump(mode="json")


def plan(replies, **options):
    """Plan with a scripted LLM. Returns the result and the messages of its last call."""
    seen, queue = [], [r if isinstance(r, str) else json.dumps(r) for r in replies]

    def respond(messages):
        seen.append(copy.deepcopy(messages))
        return queue[min(len(seen), len(queue)) - 1]
    config = P.PlannerConfig(**options)
    return P.plan(HOUSEHOLD, SEASON, WEATHER, "2018", MockLLM(respond), config, dates=DATES), seen


def broken():
    model = copy.deepcopy(GOOD)
    model["ownership"] = {**(model.get("ownership") or {}), "air_conditioner": 3}     # the survey recorded one
    return model


def test_good_reply_is_accepted_at_once():
    result, seen = plan([GOOD])
    assert (result.status, result.rounds, len(seen)) == ("accepted", 1, 1)


def test_reply_in_a_code_fence_with_comments_is_read():
    result, _ = plan(["Here it is:\n```json\n// a comment\n" + json.dumps(GOOD) + "\n```"])
    assert result.status == "accepted"


def test_bad_reply_is_repaired():
    result, seen = plan(["no JSON at all", GOOD])
    assert (result.status, result.rounds) == ("accepted", 2)
    assert [m["role"] for m in seen[1]] == ["system", "user", "assistant", "user"]


def test_plan_without_a_usable_reply_is_rejected():
    result, seen = plan(["{}"])
    assert result.status == "rejected" and result.model is None and len(seen) == 4        # 1 reply + 3 repairs


def test_verifier_defends_the_survey():
    model, violations = V.parse(json.dumps(broken()))
    if model is not None:
        model, notes = V.correct(HOUSEHOLD, model)
        violations = notes + V.verify(HOUSEHOLD, model, weather=WEATHER)
    assert violations


def test_prompt_holds_card_and_facts_and_can_leave_them_out():
    text = lambda **o: P.first_messages(HOUSEHOLD, SEASON, WEATHER, "2018", P.PlannerConfig(**o), DATES)[1]["content"]  # noqa: E731
    card = context.card(HOUSEHOLD, SEASON, DATES)
    assert card and card in text() and card not in text(card=False)
    hidden = P.withheld(HOUSEHOLD)
    assert HOUSEHOLD.facts[3] in text() and hidden.devices == {} and HOUSEHOLD.facts[3] not in hidden.facts
    assert set(re.findall(r"\$\w+", text())) <= {"$defs", "$ref"}                       # every variable is filled in


def test_simulation_is_reproducible_and_physical():
    model = plan([GOOD])[0].model
    a, b = (simulate(HOUSEHOLD, model, DATES, WEATHER, days_per_date=2) for _ in range(2))
    assert np.array_equal(a["total"], b["total"]) and a["total"].shape == (24,)
    assert (a["total"] >= 0).all() and 2 < a["total"].sum() < 60
    assert 0.2 < a["cold"].sum() < 3                                                    # one fridge


@pytest.mark.parametrize("key, budget, message", [(None, 5, "DEEPINFRA_API_KEY is not set"), ("a-key", 0, None)])
def test_paid_calls_need_a_key_and_a_budget(monkeypatch, tmp_path, key, budget, message):
    from pvs.agents import llm
    monkeypatch.setattr(llm, "CACHE", tmp_path)
    monkeypatch.setattr(llm, "setting", lambda name, default=None: key if name == "DEEPINFRA_API_KEY" else default)
    prices = {"a-paid-model": (5e-6, 25e-6)}                                             # USD per token in and out
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: pytest.fail("a paid call was sent"))
    with pytest.raises(RuntimeError, match=message) as error:
        LLM(provider="deepinfra", budget_usd=budget, prices=prices).chat("a-paid-model", [{"role": "user", "content": "hello"}])
    assert key is None or error.type is llm.BudgetExceeded
