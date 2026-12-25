# Habitricity

**LLM-based household load profiles without local meter data**

![Python 3.11](https://img.shields.io/badge/python-3.11-blue) ![License: GPL v3](https://img.shields.io/badge/license-GPLv3-blue)

![Figure 1 of the paper: the method on one home, from inputs and planner to verifier, sampler and engine](docs/images/overview.png)

This repository holds the code, prompts, country cards and settings of the paper. The method, Habitricity, writes the hourly
electricity profile of a home without any meter data from its country. A large language model (LLM) describes only how the
household lives. Ordinary code checks that description, samples days from it and computes the electricity from device
physics. We test it on 358 metered homes in 11 countries, each scored against its own meter.

The five steps of the figure:

1. **Inputs**: what a survey says about the home, a card of sourced facts about life in its country, and the weather.
2. **Planner** (LLM): writes a behavior model with routines, appliance use and time windows as probabilities, never watts.
3. **Verifier**: checks the model against the survey and on 28 trial days, and sends errors back for up to 3 repairs.
4. **Sampler**: draws exact days, minute by minute.
5. **Engine**: turns every device use into watts, and the watts into hourly kWh.

**Contents:** [Results](#results) · [Installation](#installation) · [Your API key](#your-api-key) ·
[Try one home](#try-one-home) · [Reproduce the paper](#reproduce-the-paper) · [Repository](#repository) ·
[Your own homes](#your-own-homes) · [License](#license-and-citation)

## Results

Accuracy is 1 − Σ|simulated − measured| / Σ measured over the 24 hours of the mean day, not below 0. Brackets are 95%
confidence intervals.

<img src="docs/images/accuracy.png" width="520" alt="Accuracy of every method over the 358 test homes">

All tables of the paper are in [results/](results/).

## Installation

You need Linux and **Python 3.11** (RAMP, one of the baselines, does not support 3.12).

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pytest tests            # a few seconds; no data, key or GPU needed
```

`requirements.txt` pins the exact versions of the paper. Two optional parts have their own environments, because their
packages conflict with these: the Qwen server (`requirements-server.txt`, Python 3.12) and the baseline BuildOcc
(`requirements-buildocc.txt`, Python 3.11).

## Your API key

**No key is in this repository, and most of it runs without one.** You need a key only for the two paid parts, the planner
with Claude and the baseline WattCouncil. Both call their models through [DeepInfra](https://deepinfra.com).

1. Create a key at <https://deepinfra.com/dash/api_keys>.
2. Copy the template:

   ```bash
   cp .env.example .env
   ```
3. Open `.env` and put your key after the equals sign:

   ```
   DEEPINFRA_API_KEY=your-key-here
   ```

`.env` is in `.gitignore`, so git does not pick it up. You can also `export DEEPINFRA_API_KEY=...` instead. The key is read
by `pvs/paths.py`, sent only to DeepInfra, and never printed or saved.

Paid scripts spend nothing unless you allow it: `--budget` is a hard limit in USD and its default is 0. Every reply is
kept in `outputs/llm_cache/`, so a repeated run does not pay twice.

The other settings in `.env` are optional:

| Setting | Meaning | Default |
|---|---|---|
| `PVS_LOCAL_LLM_URL` | your Qwen server, or several separated by commas | `http://127.0.0.1:8038` |
| `PVS_DATA_DIR` | folder of the datasets | `data/` |
| `PVS_OUTPUT_DIR` | folder of plans, profiles, scores and cached replies | `outputs/` |

## Try one home

An invented home in Lahore ([examples/household.json](examples/household.json)) takes you from plan to load profile
without any dataset:

```bash
python scripts/example_home.py                               # survey rules in place of the LLM: free, a few seconds
python scripts/example_home.py --planner qwen                # your Qwen server (step 2 below); up to an hour if it is busy
python scripts/example_home.py --planner claude --budget 5   # Claude, with your key
```

It prints the mean simulated day and saves the behavior model in `outputs/example/`.

## Reproduce the paper

Every script explains itself with `--help` and continues where it stopped. You do not need all twelve datasets: the scripts
use the ones you have prepared, and the tables cover those. Only the figures need all twelve.

### 1. Data

```bash
python scripts/download_data.py     # the 8 public sources, checked against their checksums
python scripts/prepare_data.py      # households, hourly loads, weather and evaluation tasks
```

Four datasets need an account or a request of your own: CER, RECON-SL, PRECON and DELM. **[docs/DATA.md](docs/DATA.md)**
says where to get them and where to put them. All raw data together take about 80 GB, unpacked files included. For a
quick start, `python scripts/download_data.py crest camsl` and `python scripts/prepare_data.py` need less than 3 GB.

### 2. Plans

**Qwen3.8-27B on your own GPUs.** Start the server in its own environment (two 48 GB GPUs per server), then plan:

```bash
GPUS=0,1 PORT=8038 scripts/serve_qwen.sh                     # in the environment of requirements-server.txt
python scripts/plan.py qwen_main --limit 1                   # first home of each dataset, as a check
python scripts/plan.py qwen_main                             # plan 1: country card and survey facts
python scripts/plan.py qwen_no_facts                         # plan 2: country card only
```

Each run took us 10 to 16 hours on four NVIDIA RTX 6000 Ada GPUs (two servers).

**Claude Opus 5.5 through DeepInfra** (paid):

```bash
python scripts/plan.py claude_main --limit 1 --budget 20     # shows what a home costs before you plan them all
python scripts/plan.py claude_main --budget <USD>
```

`--mock` replaces the LLM by simple survey rules for a free dry run of any plan run. `--list` names all runs.

### 3. Baselines

| Baseline | Command | Needs |
|---|---|---|
| CREST, survey rules, fixed timetable | none, they are simulated in step 4 | |
| RAMP, LoadProfileGenerator | `python scripts/run_ramp_lpg.py ramp`, then the same with `lpg` | CPU; LPG takes a few hours on 32 cores |
| BuildOcc | the three steps in [scripts/run_buildocc.py](scripts/run_buildocc.py) | Qwen server (about 16 hours on one), own environment |
| WattCouncil | `python scripts/run_wattcouncil.py run --budget <USD>`, then `python scripts/run_wattcouncil.py profiles` | DeepInfra key (paid) |

### 4. Scores, tables and figures

```bash
python scripts/evaluate.py          # simulate and score every experiment whose plans or profiles are there (CPU)
python scripts/make_results.py      # tables (CSV, Markdown) and figures (PDF) in outputs/results/
```

Compare your tables with [results/](results/). The sampler, the engine and the statistics have fixed seeds, so the same
plans always give the same scores. LLM replies are not exactly repeatable: a second Qwen run with new seeds changed the
mean accuracy by 0.007.

### 5. Ablations

Each ablation is a plan run in `configs/plans.json`, an engine setting, or both. **[docs/EXPERIMENTS.md](docs/EXPERIMENTS.md)**
lists every row of the paper's tables with the command that makes it.

## Repository

```
configs/                 every setting of the experiments
  plans.json               models and LLM runs (main runs and ablations)
  experiments.json         what is scored, and its name in the tables
  test_homes.json          the 358 test homes
  downloads.tsv            public files and their checksums
pvs/                     the package
  agents/                  planner, prompts, LLM client (budget, cache), plan runs
  context/                 country cards and their sources
  behaviour/               behavior model, verifier, sampler
  devices/                 device library: watts, standby, cycles, with sources
  engine/                  device physics: minutes to hourly kWh
  baselines/               CREST, RAMP, LPG, BuildOcc, WattCouncil, survey rules, fixed timetable
  data/                    one loader per dataset, weather, typical households
  evaluation/              tasks, test homes, scores, statistics
  results/                 tables and figures
scripts/                 the commands of this page
examples/                one invented home
tests/                   quick tests without data
docs/                    datasets, experiments, sources of the device library
results/                 the tables of the paper, to compare with yours
data/, outputs/          made by the scripts, not part of the repository
```

Where to look for the main parts of the paper:

| Part | File |
|---|---|
| Prompts | [pvs/agents/prompts/](pvs/agents/prompts/) |
| Country cards | [pvs/context/cards/](pvs/context/cards/README.md): eleven cards with their sources |
| Plan, verify, repair | [pvs/agents/planner.py](pvs/agents/planner.py), [pvs/behaviour/verify.py](pvs/behaviour/verify.py) |
| Behavior model (JSON schema) | [pvs/behaviour/model.py](pvs/behaviour/model.py) |
| Sampler and engine | [pvs/behaviour/sampler.py](pvs/behaviour/sampler.py), [pvs/engine/simulate.py](pvs/engine/simulate.py) |
| Scores and statistics | [pvs/evaluation/metrics.py](pvs/evaluation/metrics.py), [pvs/evaluation/statistics.py](pvs/evaluation/statistics.py) |

## Your own homes

Change `examples/household.json` to describe your home. Its fields are explained in
[pvs/data/schema.py](pvs/data/schema.py). For a country without a card, write one in the format described in
[pvs/context/\_\_init\_\_.py](pvs/context/__init__.py) and add it to `DATASET_CARD` there. A whole new dataset also needs a
loader that writes `households.jsonl` and `hourly.parquet`; [pvs/data/emarc.py](pvs/data/emarc.py) is the shortest example.

## License and citation

The code is released under the [GNU General Public License v3.0](LICENSE), because the CREST baseline is derived from the
CREST Demand Model, which has this license. [THIRD_PARTY.md](THIRD_PARTY.md) lists the material of others and its terms.
The datasets are not included and keep their own licenses.

The paper is under review. Until it appears, please cite:

```bibtex
@unpublished{habitricity2026,
  title  = {Habitricity: {LLM}-Based Household Load Profiles without Local Meter Data},
  author = {Anonymous},
  year   = {2026},
  note   = {Under review}
}
```
