# Country cards

One card per country and period, eleven in all:

| Code | Card | Dataset |
|---|---|---|
| `ES` | Spain: Basque Country and Navarre, 2014–2022 | `goiener` |
| `IN` | India: Pune, Aurangabad, Kanpur, Gonda, 2018–2020 | `emarc` |
| `INU` | India: Mathura and Bareilly (urban), 2019–2021 | `ceew` |
| `JP` | Japan: Tokyo, 2017–2018 | `camsl` |
| `KE` | Kenya: solar mini-grids, 2018–2025 | `minigrid_ke` |
| `LK` | Sri Lanka: RECON-SL areas, 2023–2024 | `reconsl` |
| `NG` | Nigeria: solar mini-grids, 2020–2025 | `minigrid_ng` |
| `PK` | Pakistan: Lahore, 2018–2019 | `precon` |
| `UK` | United Kingdom: Edinburgh, the Lothians and Fife, 2016–2018 | `ideal` |
| `UY` | Uruguay, 2019–2020 | `ecd_uy` |
| `ZA` | South Africa, 2004–2014 | `delm_za` |

Ireland (`cer`) has no card: its homes were planned without one.

Each card has four files:

| File | Content | Shown to the planner |
|---|---|---|
| `<code>.md` | the card | yes, only the lines for the home's place, season and dates |
| `<code>_tierB.md` | national time-use statistics | no |
| `<code>_tierC.md` | electricity consumption figures | no |
| `<code>_sources.md` | the source behind every `S` number | no |

The line format is explained in [pvs/context/\_\_init\_\_.py](../__init__.py).
