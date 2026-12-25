# Material of others

| What | Where in this repository | Source | Terms |
|---|---|---|---|
| CREST Demand Model v2.3.3 | `pvs/baselines/crest.py` re-implements its occupancy and appliance model; `pvs/devices/library.csv` holds its appliance ratings. The workbook is downloaded, not included | Loughborough University, [figshare 22693271](https://ndownloader.figshare.com/files/22693271) | GPL v3 |
| RAMP | package `rampdemand` 0.5.2, run unmodified; `pvs/baselines/ramp.py` holds household inputs from its published examples | [RAMP-project/RAMP](https://github.com/RAMP-project/RAMP) | EUPL v1.2 or later |
| RAMP-EU cooking inputs | `pvs/baselines/ramp_inputs/eu_cooking/`, unmodified | [Zenodo 7118534](https://zenodo.org/records/7118534) | EUPL v1.1, copy in the folder |
| LoadProfileGenerator | package `pyloadprofilegenerator` 0.2.0, which downloads the program (v11.0.0) on first use; run unmodified | [FZJ-IEK3-VSA/LoadProfileGenerator](https://github.com/FZJ-IEK3-VSA/LoadProfileGenerator) | MIT |
| BuildOcc | package `buildocc` 1.0.1, installed from its repository; `scripts/buildocc_agents.py` calls it | [humanbuildingsynergy/BuildOcc](https://github.com/humanbuildingsynergy/BuildOcc) | Apache 2.0 |
| WattCouncil | `pvs/baselines/wattcouncil/`: a port of its consumption stage, with prompts and schema copied unchanged (`SOURCE_SHA256.txt`) | the authors' code, [arXiv:2607.10720](https://arxiv.org/abs/2607.10720) | stated there as "Research infrastructure - use as needed" |

The datasets and their licenses are in [docs/DATA.md](docs/DATA.md). The facts in the country cards and the device library
name their sources: `pvs/context/cards/*_sources.md` and [docs/DEVICE_SOURCES.md](docs/DEVICE_SOURCES.md).
