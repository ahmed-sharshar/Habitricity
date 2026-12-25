# Datasets

The evaluation uses 12 datasets of measured household electricity from 11 countries. None of them is in this repository:
each has its own license, and some may only be used by people who registered for them. Put them in `data/raw/<name>/`
(or under `PVS_DATA_DIR`), then run `scripts/prepare_data.py`.

## Downloaded by the script

`python scripts/download_data.py [names]` fetches these files, continues interrupted downloads, and compares every file
with the checksum its repository publishes, where there is one.

| Name | Dataset | Place and years | Source | License | Size |
|---|---|---|---|---|---|
| `ideal` | IDEAL Household Energy Dataset | Scotland, UK, 2016-18 | [doi:10.7488/ds/2836](https://doi.org/10.7488/ds/2836) | CC BY 4.0 | 16 GB |
| `emarc` | eMARC | India, 2018-20 | [doi:10.7910/DVN/YJ5SP1](https://doi.org/10.7910/DVN/YJ5SP1), [doi:10.7910/DVN/HUMNAQ](https://doi.org/10.7910/DVN/HUMNAQ) | CC0 | 0.4 GB |
| `ceew` | CEEW smart meters | Mathura and Bareilly, India, 2019-21 | [doi:10.7910/DVN/GOCHJH](https://doi.org/10.7910/DVN/GOCHJH) | CC0 | 1 GB |
| `camsl` | CAMSL | Tokyo, Japan, 2017-18 | [doi:10.17632/cmpsyncmmk.1](https://doi.org/10.17632/cmpsyncmmk.1) | CC BY 4.0 | 0.4 GB |
| `minigrid` | Community solar mini-grids, scored as two datasets (`minigrid_ke`, `minigrid_ng`) | Kenya and Nigeria, 2018-25 | [doi:10.5281/zenodo.22149102](https://doi.org/10.5281/zenodo.22149102) | CC BY-SA 4.0 | 9 GB |
| `goiener` | GoiEner smart meters | Spain, 2014-22 | [doi:10.5281/zenodo.7362094](https://doi.org/10.5281/zenodo.7362094) | CC BY 4.0 or CC BY-SA (the record says both) | 2 GB |
| `ecd_uy` | ECD-UY, total household consumption | Uruguay, 2019-20 | [figshare collection 5428608](https://doi.org/10.6084/m9.figshare.c.5428608) | CC0 | 24 GB |
| `crest` | CREST Demand Model v2.3.3 (baseline and device ratings, not a dataset) | UK | [figshare file 22693271](https://ndownloader.figshare.com/files/22693271) | GPL v3 | 7 MB |

`goiener` and `ecd_uy` need GNU tar with zstd support (`tar --zstd`). Unpacked files are kept in
`data/raw/<name>/extracted/`; for `goiener` they take another 13 GB.

If you download `ceew` or `minigrid` by hand instead, add an empty file `<file name>.ok` beside every file: the loaders read
only files that are marked as complete.

## Requested or downloaded by you

| Name | Dataset | Place and years | Where to get it | License |
|---|---|---|---|---|
| `cer` | CER Smart Metering Trial | Ireland, 2009-10 | [doi:10.57760/sciencedb.17619](https://doi.org/10.57760/sciencedb.17619), Science Data Bank | CC BY 4.0 |
| `reconsl` | RECON-SL | Sri Lanka, 2023-24 | [doi:10.21227/n1dk-q860](https://doi.org/10.21227/n1dk-q860), IEEE DataPort (login) | CC BY 4.0 |
| `precon` | PRECON | Lahore, Pakistan, 2018-19 | access form of the LUMS Energy Informatics Group; paper [doi:10.1145/3307772.3328317](https://doi.org/10.1145/3307772.3328317) | terms of the form |
| `delm_za` | Domestic Electrical Load Metering, hourly data | South Africa, 1994-2014 (used: 2004-14) | [doi:10.25828/56nh-fw77](https://doi.org/10.25828/56nh-fw77), DataFirst (application) | licensed access |

Folders the loaders expect:

```
data/raw/cer/
  File1.txt.zip ... File6.txt.zip
  CER_Electricity_Data/Survey data - CSV format/Smart meters Residential pre-trial survey data.csv
  CER_Electricity_Documentation/SME and Residential allocations.csv
data/raw/reconsl/extracted/data/          data.zip of the dataset, unpacked
  survey_data/
  consumption_data/smart_meter/15min_interval/
data/raw/precon/
  Metadata.csv
  PRECON.zip                              unpacked by the loader
data/raw/delm_za/
  hourly_amps/2004_A.csv ... 2014_A.csv   from the zip files of DataFirst
  program/delm-program-files/delprocess/  from delm-program-files.zip
```

## What `prepare_data.py` makes

```
data/processed/<name>/
  households.jsonl    one household per line: survey answers and metadata (pvs/data/schema.py)
  meter_checks.jsonl  facts taken from the meters (quality checks); no method ever sees them
  hourly.parquet      measured kWh by home, date and hour (local clock)
  split.json          development and test homes, by a hash of the home's id
  tasks.jsonl         evaluation tasks: measured mean day, and the dates every method simulates
data/processed/weather/<place>.parquet    ERA5 through the Open-Meteo archive (no key needed)
```

Each loader explains its choices at the top of the file: units, clock, missing data, and which homes are left out. Three are
worth knowing before you compare with other work:

- **CER**: the released values behave like kW, not kWh per half hour. We multiply them by 0.5, which reproduces the 12 kWh a
  day of the trial's own report ([pvs/data/cer.py](../pvs/data/cer.py)).
- **IDEAL**: the clamps measure apparent power, so the energy is not exactly the billed one
  ([pvs/data/ideal.py](../pvs/data/ideal.py)).
- **DELM**: the hourly files hold current only, so energy assumes 230 V and a power factor of 1
  ([pvs/data/delm_za.py](../pvs/data/delm_za.py)).

## Test homes

`configs/test_homes.json` lists the 358 test homes and the season in which each is scored: 30 per dataset, 28 for PRECON. The
rule behind the choice uses survey answers and metadata, never a load. `python scripts/select_homes.py` applies it to
your copy of the data and compares the outcome with the file.
