# Experiments

An experiment is a line in [configs/experiments.json](../configs/experiments.json). It is made in two steps:

1. **Plans**, if it needs new ones: `python scripts/plan.py <plan run>`. The runs are defined in
   [configs/plans.json](../configs/plans.json).
2. **Scores**: `python scripts/evaluate.py <experiment>`. Without a name, it scores every experiment whose plans are
   complete. This step runs on the CPU and calls no LLM.

`python scripts/make_results.py` then writes the tables and figures. Rows without scores are left out.

## Main results

| Row | Experiment | Plan runs or script |
|---|---|---|
| Ours, Claude Opus 5.5 | `claude` | `claude_main` (paid) |
| Ours, Qwen3.8-27B | `qwen` | mean of `qwen_main` and `qwen_no_facts` |
| Ours, Qwen3.8-27B, one plan | `qwen_one_plan` | `qwen_main` |
| CREST, survey rules, fixed timetable | `crest`, `survey`, `fixed` | simulated by `evaluate.py` |
| RAMP, LoadProfileGenerator | `ramp`, `lpg` | `scripts/run_ramp_lpg.py` |
| BuildOcc | `buildocc` | `scripts/run_buildocc.py` and `scripts/buildocc_agents.py` |
| WattCouncil | `wattcouncil` | `scripts/run_wattcouncil.py` (paid) |

The two reference rows of the table (mean and median of the other homes) use the meters of the other test homes of the same
dataset. They show what local data would give; they are not methods for a country without data.

## What the planner is told, and how it is run

All of these use Qwen and are compared with `qwen_one_plan`.

| Row | Experiment | Plan run |
|---|---|---|
| No country card | `no_card` | `qwen_no_card` |
| Card of another country | `other_card` | `qwen_other_card` |
| Card without overlapping surveys | `card_without_overlap` | `qwen_card_without_overlap` |
| No survey facts in the prompt | `no_facts` | `qwen_no_facts` |
| No survey facts, new random seeds | `no_facts_2` | `qwen_no_facts_2` |
| No survey facts in prompt or engine | `no_facts_anywhere` | `qwen_no_facts` |
| Neither card nor survey facts | `place_only` | `qwen_place_only` |
| No card, no survey facts anywhere | `place_only_anywhere` | `qwen_place_only` |
| No reasoning; low; medium effort | `no_reasoning`, `low_effort`, `medium_effort` | `qwen_no_reasoning`, `qwen_low_effort`, `qwen_medium_effort` |
| Temperature 0.6 instead of 1.0 | `temperature_06` | `qwen_temperature_06` |
| Same settings, new random seeds | `repeat` | `qwen_repeat` |
| Two plans, same input | `two_plans_same_input` | `qwen_main`, `qwen_repeat` |
| Two plans, one without survey facts | `two_plans` | `qwen_main`, `qwen_no_facts` |
| The same with a new second plan | `two_plans_again` | `qwen_main`, `qwen_no_facts_2` |
| Two plans, both without survey facts | `two_plans_no_facts` | `qwen_no_facts`, `qwen_no_facts_2` |

"Overlapping surveys" are surveys that may include the tested homes. Facts from them carry the mark `{P}` in the cards.

## Parts of the method

These exist for both planners: put `claude_` or `qwen_` before the name, for example `qwen_without_timing`. The rows on the
sampler, the engine and the evaluation reuse the main plans, so they need no LLM.

| Row | Experiment | New plan runs |
|---|---|---|
| All six parts below removed | `<planner>_without_all` | |
| One day per date, not 8 | `<planner>_one_day_per_date` | |
| No minimum spread | `<planner>_without_timing` | |
| No duty cycle for cooking | `<planner>_without_cooking` | |
| Simpler AC and fans | `<planner>_without_climate` | |
| No base load | `<planner>_without_base_load` | |
| No local values | `<planner>_without_local` | |
| No verifier; no repair | `<planner>_no_verifier`, `<planner>_no_repair` | the same names |
| Up to 5 repairs, not 3 | `qwen_five_repairs` | the same name |
| 5 dates per task, not 3 | `<planner>_five_dates` | |
| 16 days per date, not 8 | `<planner>_sixteen_days` | |

The verifier runs need few or no new LLM calls after the main run: their first replies are the same requests and come from
`outputs/llm_cache/`. What each engine part does is described in [pvs/engine/parts.py](../pvs/engine/parts.py).

## Development homes

The second Qwen plan was added after the tests above had been run on the test homes. To check that it does not only fit
them, we repeated the comparison on 233 development homes, none of which is a test home (20 per dataset, but 19 in IDEAL and
14 in PRECON).

| Experiment | Plan runs |
|---|---|
| `dev_one_plan` | `qwen_dev_main` |
| `dev_no_facts` | `qwen_dev_no_facts` |
| `dev_two_plans` | both |
| `dev_crest` | |

These two runs allow 48,000 tokens per reply instead of 64,000.

## Files

```
outputs/
  plans/<plan run>/<dataset>/<home>.json          behavior model, status and verifier messages of every round
  profiles/<setting>/<plan run or method>/<dataset>.json   simulated hourly kWh of every task
  scores/<experiment>.json                        scores of every home
  results/                                        tables and figures
  llm_cache/                                      every LLM request and reply
```

Delete a plan file to plan that home again; delete its reply in `llm_cache/` as well to get a new answer from the LLM.
