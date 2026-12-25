# Appliance power for AC solar mini-grid homes (rural Kenya / Niger Delta), 2018-2025

No value comes from the evaluated mini-grids: nothing here uses the meters or customer data of their operator (Renewvia), the evaluated dataset (Zenodo 22149102) or papers that analyse it. The Duke cohort study (Carabajal et al., arXiv 2401.02445, Kenya+Nigeria) was left out because it uses Renewvia sites. The GIZ Kalobeyei mini-grid brief was also left out (Renewvia site). The IFC Kakuma-Kalobeyei study (S9) is an independent household survey. It is used only for ownership shares.

Tags:
- **[measured]**: laboratory or field measurement.
- **[nameplate]**: rating read off the device in a field audit.
- **[assumed]**: modelling assumption made by the source.
- **[retail]**: retail or manufacturer specification, used only as a last resort.
- **[snippet]**: seen only in a search-result excerpt; the primary document was not opened.
- **[derived]**: calculated from a cited value.

The most relevant field evidence is S1 (Blodgett et al. 2017). It is a nameplate audit of 86 customers on 8 Vulcan/SteamaCo **AC** solar mini-grids in rural Kenya: Barsaloi and Opiroi in Samburu, Entesopia in Kajiado, and others. Mean measured customer consumption there was **113 Wh/day**, which is in the target 0.03-0.3 kWh/day band. Nameplate values overstate the real draw. EforA tests (S3, S5) found that tested TV power is below the rated power in almost every case.

---

## 1. LED lighting

| Item | On (W) | Standby (W) | AC/DC on AC mini-grids | Range (W) | Lumens | Source |
|---|---|---|---|---|---|---|
| AC LED bulb, Kenyan mini-grid homes (audit) | 6.9 mean [nameplate] | 0 | AC (230 V E27/B22) | 5-20 | n/a | S1 Table 6 |
| AC CFL still in use (operator supplied 1 CFL on connection) | 11.1 mean [nameplate] | 0 | AC | 9-20 | n/a | S1 |
| Typical AC LED bulb, model value | 5 [derived] | 0 | AC | 3-9 | ~400-500 lm at ~80-100 lm/W [retail] | S1 + S2 efficacy context |
| DC SHS bulb (contrast) | 3 [measured system] | 0 | DC | 1-6 | ~100 lm/W avg for Global LEAP DC luminaires 1-6 W (2013); pico products 87 lm/W avg (25-158) | S2 (LBNL, citing Global LEAP / Lighting Global); S14 (Oxford nano-grid: 3 x 3 W DC LED) |
| Efficient 150 lm SHS lamp (LBNL design case) | ~1.5 [assumed] | 0 | DC | - | 150 lm | S2 |

Notes:
- 40-60 W-equivalent AC LED retrofit lamps draw 9-11 W (S2). The 9 W library value fits a 60 W-equivalent lamp. Mini-grid homes mostly use 3-7 W lamps.
- Usage hours from the S1 audit: 3.0 h/day per CFL (customer estimate).

## 2. Mobile phone charging

| Item | W while charging | Standby (W) | AC/DC | Range (W) | Energy / hours per full charge | Source |
|---|---|---|---|---|---|---|
| Phone charger (Kenyan mini-grid audit) | 3.7 mean [nameplate] | ~0.1-0.3 no-load [snippet] | AC wall adapter (USB 5 V) | 2-6 | - | S1 Table 11 |
| Feature/basic phone | ~2.5-4 [derived] | ~0.1-0.3 | AC adapter | 2-5 | Battery 3.7 Wh (Lighting Global reference basic phone). About 4-5 Wh at the wall, about 1-1.5 h | S15; S2 assumes 10 Wh/charge incl. losses [assumed] |
| Smartphone (low-cost Android, 3000-5000 mAh) | ~5-7 [derived] | ~0.1-0.3 | AC adapter 5 V 1-2 A | 4-10 | Battery 11-19 Wh. About 14 Wh at the wall (Pixel 4) [snippet]. About 2-3 h | S16 [snippet]; S6 (iPhone 4 charger 4 W) [measured] |

Notes:
- Audit hours of use: 2.3 h/day per phone charger (S1).
- In Kakuma-Kalobeyei, 94% of households own a mobile phone (S9).

## 3. Radio

| Item | On (W) | Standby (W) | AC/DC | Range (W) | Source |
|---|---|---|---|---|---|
| Mains radio / radio-cassette (Kenyan mini-grid audit) | 26 mean [nameplate] | ~0.5-1 [weak] | AC | 18-50 | S1 Table 6 |
| Small portable radio | 1 [assumed] | 0 | DC/battery; often charged or run from AC adapter | 0.5-3 | S2 |
| Small radio with rechargeable battery, charging from mains | ~2-5 [derived, weak] | ~0.2 | AC adapter | - | no primary source; treat like a phone charge |

Notes:
- Radio nameplates are almost certainly well above the average draw at normal volume. A model value of **5-10 W** for an AC radio is a reasonable midpoint, but no measured value was found. The evidence here is weak.
- Ownership: 23% in Kakuma-Kalobeyei (S9).

## 4. TVs and set-top boxes

| Item | On (W) | Standby (W) | AC/DC | Range (W) | Source |
|---|---|---|---|---|---|
| 19" efficient LED TV | 9-10 [measured] (rated 15) | ≤0.5 (Global LEAP spec) | AC/DC or DC | 9-15 | S3 (EforA Nigeria lab test TV19-SRF); S2 (19" DC TV 10 W) |
| 24" efficient solar DC TV | 10 [measured] (rated 12) | ≤0.5 | DC | 7-12 | S3 (24CE61); M-KOPA 24" 7.2 W [snippet] S11 |
| 24" mainstream AC TV (Nigeria market) | 18-27 [measured] | ≤0.5 [weak] | AC | 18-36 | S3 (24MT48AF-PT 18 W; PV-JP24BT151NV 21 avg / 27 max, rated 36) |
| 15-24" range, Global LEAP tests | 13.6-24.8 normalised to 23" [snippet] | 0.5 (22" tested) | - | - | S4 |
| 32" AC LED TV (Nigeria market) | 27-34 avg [measured] | ≤0.5 [weak] | AC | 27-38 (rated 40-50; market rating range 15-56) | S3 (TS2 27/29; LE32K6000 32/36; HX32N2176H 34/38) |
| 32" best off-grid TV | 8-14 [measured] | ≤0.5 | DC | - | S5 (8 W, 2019); S4 (13.6 W, 2017) |
| TV on Kenyan AC mini-grids (audit, mixed sizes) | 61 mean [nameplate] | - | AC | 36-92 | S1 |
| Satellite/terrestrial decoder (DStv/GOtv/StarTimes) | 19.5 mean [nameplate] | ~5-12 (many pay-TV boxes do not truly sleep) [weak] | AC (12 V adapter) | 4-20 | S1 (18-20 W); S6 (DStv single-LNB 14 W) [measured]; GOtv 12 V 1.2 A adapter (≤14 W) [retail][snippet]; StarTimes satellite decoder 4 W [retail][snippet] S12 |
| Small LCD TV + DStv decoder in standby (combined) | - | 12 [measured] | AC | - | S6 (23" Samsung LCD + DSTV 933: 60-103 W on, an older CCFL-era set) |

Notes:
- Off-grid TV EEI by year: 2017 mean 0.101 W/in², best 0.032 W/in² (S4). A 16:9 24" screen is about 246 in², giving 25 W mean and 8 W best [derived]. A 32" screen is about 437 in², giving 44 W mean [derived].
- By 2019-2020, TVs were 48% more efficient than 2016 models (S5). Many African-market TVs of similar size draw 20-40 W (S5).
- Nigeria market: 77% of TVs are AC, 21% AC/DC, about 1% DC (S3). Mini-grid homes use **AC TVs**.
- Audit TV use: 3.8 h/day (S1). Ownership in Kakuma-Kalobeyei: TV 21%, decoder 3% (S9).
- Recommended model values: 24" AC TV **20 W**, 32" AC TV **35 W**, standby **0.5 W**. Decoder **10-15 W on, 5-8 W standby** (weak).

## 5. Fans

| Item | On, max speed (W) | Standby (W) | AC/DC | Range (W) | Source |
|---|---|---|---|---|---|
| Table fan, DC (off-grid) | 9.6 median [measured] | 0 | DC | 1.9-30.6 | S4 Table 10 (n=20) |
| Table fan, AC | 12.2 median [measured] | 0 | AC | 11.4-52.1 | S4 (n=4) |
| Pedestal fan, DC | 11.2 median [measured] | 0 | DC | 6.9-28.1 | S4 (n=10) |
| Pedestal fan, AC | 26.6 median [measured] | 0 | AC | 13.0-41.5 | S4 (n=4) |
| On-grid European table / pedestal fans (contrast) | 34.4 / 46.8 median rated | - | AC | - | S4 Table 13 (Topten) |
| Pakistan market pedestal fans (tested) | 14-34 [measured] | 0 | AC | - | S5 |
| Ceiling fan, standard AC induction | ~70 [assumed] | 0 | AC | 50-80 | S2 |
| Ceiling fan, BLDC super-efficient | ~30 [assumed] | 0 | AC-input BLDC | 25-35 | S2 |
| Fan on Kenyan mini-grid (audit) | 20 [nameplate] | 0 | AC | - | S1 |

Notes:
- Nigeria fan market: 54% AC, 41% AC/DC, 3% DC. Pedestal fans make up 62% of models (S3). Fan penetration in Nigeria is 26% versus 6-8% across rural Africa (S3). Fans are relevant for the Niger Delta and rare in Turkana and Marsabit. Only 2 fans were found in the 86-customer Kenyan audit (S1).
- Recommended model values: AC table/pedestal fan **20-30 W**, ceiling fan **60-75 W**.

## 6. Refrigerator / chest freezer

| Item | Mean power (W) | Daily energy | AC/DC | Range | Duty cycle (hot climate) | Source |
|---|---|---|---|---|---|---|
| Off-grid refrigerator (fridge only), lab 32 °C | 19-22 [derived] | 0.45-0.52 kWh/day [measured] by size class | DC mostly | 0.45 (≤50 L) - 0.52 (>100 L) | - | S5 Fig. 13 |
| Off-grid refrigerator-freezer, lab 32 °C | ~38-53 [derived] | 0.90-1.28 kWh/day [measured] | DC/AC | - | - | S5 |
| All off-grid fridges, 32 °C vs 43 °C | 31 vs 52 [derived] | 0.739 vs 1.254 kWh/day [measured] (+70%) | - | - | - | S4 |
| Field vs lab | - | up to +124% in the field for 88% of units [snippet] | - | - | - | S13 |
| Nigerian AC refrigerator-freezer (Sample A) | 22 [derived] | 0.538 kWh/24 h [measured] | AC | - | - | S3 |
| Typical large refrigerator, input power rating | - | - | AC | 50-130 W running | ~30-60% at 32 °C [derived]: 20-50 W mean / 50-130 W running | S5 |
| Standard AC chest freezer 100-200 L | ~40-80 [derived, weak] | ~1-2 kWh/day at 32-43 °C [weak] | AC | - | ~40-70% [weak] | no good primary source; scaled from S4 and S5 temperature effect |
| Freezer on Kenyan mini-grid (audit) | 19 [nameplate, implausibly low] | - | AC | - | - | S1 |

Notes:
- Ownership is very low: refrigerator 1% and stand-alone freezer 1% in Kakuma-Kalobeyei (S9). Rural Kenya penetration is about 1% (S4). Rural Nigeria is about 11% [snippet] (S8).
- Recommended model values: fridge **25 W mean** (0.6 kWh/day). Chest freezer **50-60 W mean** (1.2-1.5 kWh/day).

## 7. Sound system / speaker / DVD player

| Item | On (W) | Standby (W) | AC/DC | Range (W) | Source |
|---|---|---|---|---|---|
| Music system (Kenyan mini-grid audit) | 52.5 mean [nameplate] | ~1-3 [weak] | AC | 25-80 | S1 |
| Woofer / active speaker | 22 mean [nameplate] | ~1 [weak] | AC | 15-30 | S1 |
| DVD player | 21 mean [nameplate] | ~1 [weak] | AC | 10-25 | S1; S6 41 W [measured, SA]; 5-17 W by model (LBNL, cited in S1) |

Notes:
- Average draw depends on volume (S1). For a home speaker, use about 10-20 W average. The evidence is weak.
- Ownership: DVD/video player 2% in Kakuma-Kalobeyei (S9).

## 8. Hair clipper / shaver; electric iron; power caps

| Item | On (W) | Standby (W) | AC/DC | Range (W) | Source |
|---|---|---|---|---|---|
| Hair clipper | 10 (AC/DC models) / 15 (AC models) [retail, from EforA survey] | 0 | AC mostly | 10-15 | S3 (Nigeria 2020 market survey) |
| Shaver | 10 [assumed] | 0 | AC | - | S1 survey assumption |
| Electric dry iron | 1100 [nameplate] | 0 | AC | 750-1500 (1500 assumed in survey) | S1 audit; 750-1100 / 1200 W [snippet] S17 |
| Hair dryer / blow dryer | 900 [nameplate] | 0 | AC | - | S1 |

Use on small mini-grids:
- Irons and hair dryers were found in the S1 audit of Kenyan AC solar mini-grids. On those grids they were used, not banned.
- Electric iron ownership in Kakuma-Kalobeyei is 1% (3% in Kakuma town) (S9). After lighting, rural Kenyans most want to own TVs, irons and refrigerators [snippet] (S1 context).
- The World Bank MTF puts irons in Tier 4 (800 W-2 kW). Lights, phones and radios are Tier 1 (3-49 W). TVs, fans and DVD players are Tier 2 (50-199 W) (S7).
- Mini-grid smart meters such as SparkMeter support per-customer load limits that the operator sets remotely. Above the limit the meter trips [snippet] (S10). The median installed mini-grid capacity is about 123 W per connection; Nigerian mini-grids average about 75 W of peak per customer [snippet] (S8).
- I found no published, sourced household power cap value for the target operators.

## 9. Laptop; Wi-Fi router / MiFi

| Item | On (W) | Standby (W) | AC/DC | Range (W) | Source |
|---|---|---|---|---|---|
| Laptop (11.6") | 25 [measured] | ~0.5-1 | AC adapter | 15-60 | S6; S1 audit 60 W [nameplate] |
| Wi-Fi DSL router | 6 [measured] | (always on) | AC adapter | 4-8 | S6 |
| MiFi / 4G pocket router | ~2-3 [weak, no source found] | - | USB/AC | 1-5 | none |

Notes:
- Ownership: computer/laptop 3% in Kakuma-Kalobeyei (S9). Desktops are rare: 3 were found in the Kenyan audit (S1).

## 10. Other devices

| Item | On (W) | Standby (W) | AC/DC | Range (W) | Source |
|---|---|---|---|---|---|
| Fluorescent tube light | 18 [nameplate] | 0 | AC | - | S1 |
| Security light (LED flood / bulkhead) | ~10-20 [weak] | 0 | AC | 5-30 | no primary source; ownership 3-4% (S9) |
| Solar lantern / torch charging from mains | ~2-5 [weak, derived] | ~0.1 | AC adapter | - | treat like a phone charge (3-10 Wh battery) |
| Hair "rolling kit" / small salon tools | 12 [nameplate] | 0 | AC | - | S1 |
| Small water pump (AC) | 370-1500 rated | 0 | AC | - | S3 (Nigeria market); rare in homes |
| Soldering iron | 40 [nameplate] | 0 | AC | - | S1 (business use) |

## Share of household load (reference only)

- Most rural mini-grid users use electricity mainly for lighting, radio and phone charging, for a limited time each day [snippet] (S8 search context).
- Only about 23% of connected households own appliances other than a lamp, phone or radio, and those are mostly TVs [snippet]. This comes from a Rwanda grid-connection study; reference only.
- In an average rural sub-Saharan African household, lighting is more than 50% of total electricity consumption [snippet] (S18).
- In smaller solar home systems, 54% of energy went to TV viewing; larger systems prioritised lighting [snippet] (likely S19, SHS not mini-grid; attribution to S19 is unverified).
- Typical mini-grids have 5-35 kWh/month per customer (S8). Residential customers on African mini-grids use 6-8 kWh/month [snippet].
- Kenyan Vulcan/SteamaCo mini-grids: 113 Wh/day measured per customer (S1).
- LBNL super-efficient SHS: four lamps, a 19" TV, a phone charger and a radio together draw about 18 W connected load and 77 Wh/day. The same service with standard appliances needs 86 W and 349 Wh/day (S2).

---

## Summary table (recommended model values for the simulator)

| key | AC/DC (as used on AC mini-grid) | power_w | standby_w | source key |
|---|---|---|---|---|
| led_bulb_ac | AC | 5 (range 3-9; audit mean 6.9) | 0 | S1, S2 |
| cfl_bulb_ac | AC | 11 | 0 | S1 |
| led_bulb_dc_shs (contrast) | DC | 2-3 | 0 | S2, S14 |
| phone_charge_feature | AC adapter | 3 (about 1.5 h/charge) | 0.1 | S1, S15, S2 |
| phone_charge_smart | AC adapter | 6 (about 2.5 h/charge) | 0.1 | S16 [snippet], S6 |
| radio_ac | AC | 8 (nameplate 18-50) | 0.5 | S1, S2 (weak) |
| radio_small_rechargeable | AC adapter | 2 | 0.2 | S2 (weak) |
| tv_19_24_ac | AC | 20 (efficient 10; range 9-27) | 0.5 | S3, S4, S5 |
| tv_19_24_dc_efficient | DC | 10 | 0.5 | S3, S2 |
| tv_32_ac | AC | 35 (range 27-38) | 0.5 | S3 |
| tv_32_dc_efficient | DC | 12 (best 8) | 0.5 | S5, S4 |
| set_top_box | AC | 12 (range 4-20) | 6 (weak) | S1, S6, S12 |
| fan_table_pedestal_ac | AC | 25 (median 12-27) | 0 | S4 |
| fan_table_pedestal_dc | DC | 11 | 0 | S4 |
| fan_ceiling_ac | AC | 70 (BLDC 30) | 0 | S2 |
| fridge_efficient | DC/AC | 22 mean (0.5 kWh/d at 32 °C) | - | S5, S3 |
| fridge_freezer_ac | AC | 40 mean (≈1 kWh/d; +70% at 43 °C) | - | S5, S4 |
| chest_freezer_ac | AC | 55 mean (1.3 kWh/d; weak) | - | S4, S5 (derived) |
| sound_system | AC | 15 avg (nameplate 25-80) | 1 | S1 (weak) |
| dvd_player | AC | 15 (range 5-25) | 1 | S1 |
| hair_clipper | AC | 12 (10-15) | 0 | S3 |
| iron_dry | AC | 1100 (750-1500) | 0 | S1, S17 |
| laptop | AC adapter | 25 (15-60) | 0.5 | S6, S1 |
| wifi_router | AC adapter | 6 | 6 (always on) | S6 |
| mifi | USB/AC | 2.5 | - | none (weak) |
| security_light | AC | 15 | 0 | none (weak) |
| tube_light | AC | 18 | 0 | S1 |

## Sources

- **S1** Blodgett, C., Dauenhauer, P., Louie, H., Kickham, L. "Accuracy of energy-use surveys in predicting rural mini-grid user consumption." *Energy for Sustainable Development* 41 (2017) 88-105. Eight Vulcan/SteamaCo AC solar mini-grids in Kenya, with a nameplate audit of 86 customers (Tables 5-7, 11-12). https://strathprints.strath.ac.uk/61818/1/Blodgett_etal_ESD2017_Accuracy_of_energy_use_surveys_in_predicting_rural_mini_grid.pdf
- **S2** Phadke, A., Jacobson, A., Park, W.Y., Lee, G.R., Alstone, P., Khare, A. "Powering a Home with Just 25 Watts of Solar PV: Super-Efficient Appliances Can Enable Expanded Off-Grid Energy Service Using Small Solar Power Systems." LBNL-175726, Lawrence Berkeley National Laboratory, 2015. https://eta-publications.lbl.gov/sites/default/files/lbnl-175726.pdf
- **S3** Efficiency for Access Coalition. "Off- and Weak-Grid Solar Appliance Market: Nigeria (Country Profile)." June 2021. Lab tests of 6+3 TVs, pedestal fans and 2 fridges; 2020 market survey. https://efficiencyforaccess.org/wp-content/uploads/Efficiency-for-Access_Nigeria-Country-Profile.pdf
- **S4** Lai, E., Muir, S., Erboy Ruff, Y. (CLASP). "Off-grid appliance performance testing: results and trends for early-stage market development." *Energy Efficiency* (Springer), 2019. doi:10.1007/s12053-019-09793-z. https://www.clasp.ngo/wp-content/uploads/2021/01/Off-Grid-Appliance-Performance-Testing_Results-and-Trends.pdf
- **S5** Efficiency for Access / CLASP. "2021 Appliance Data Trends." January 2021. https://efficiencyforaccess.org/wp-content/uploads/2021-ApplianceDataTrends.pdf
- **S6** PowerSaving (South Africa). "Appliance Power Ratings" and "TV (Small LCD) & DSTV Decoder" measured appliance tests, undated. https://powersaving.co.za/appliance-tests/appliance-ratings/ and https://powersaving.co.za/appliance-tests/entertainment-appliances/tv-small-lcd-dstv-decoder/
- **S7** World Bank ESMAP. Multi-Tier Framework capacity tiers and indicative appliances (energypedia summary). https://energypedia.info/wiki/The_Multi-Tier_Framework_for_Measuring_Energy_Access [snippet-level for the tier list]
- **S8** ESMAP / World Bank. "Mini Grids for Half a Billion People: Market Outlook and Handbook for Decision Makers." 2022. https://documents1.worldbank.org/curated/en/099635009232259510/pdf/P1751510dd4ab407e083a6098d1905fa94f.pdf (5-35 kWh/month verified; W per connection [snippet])
- **S9** IFC / Kakuma Kalobeyei Challenge Fund. "Energy Sector Baseline Study in the Kakuma-Kalobeyei Refugee-Hosting Area in Kenya." 2022. Household survey, n=1,001; Table 11 appliance ownership. https://kkcfke.org/wp-content/uploads/2022/07/KKCFEnergyStudyReport_final.pdf
- **S10** SparkMeter product information on per-customer load limiting [snippet]. https://www.engineeringforchange.org/solutions/product/sparkmeter/
- **S11** VeraSol Product Database, TV entries (e.g. M-KOPA LE24H02 7.2 W) [snippet, login wall]. https://data.verasol.org/products/tv/m-kopa-solar9?viewall=true
- **S12** StarTimes satellite decoder announcement (4 W) [retail][snippet]. https://ameyawdebrah.com/startimes-unveils-new-digital-satellite-decoder/ ; GOtv 12 V adapter [retail][snippet]. https://www.techsawa.com/electricals/shopping-for-a-gotv-dstv-zuku-decoder-adapter-what-not-to-buy/
- **S13** Global LEAP / Efficiency for Access refrigerator field testing (Uganda 2018) and "Solar Appliance Technology Brief: Refrigerators" (June 2021: fridge 0.5-0.6 kWh/day, R-F 1 kWh/day). https://www.clasp.ngo/wp-content/uploads/2021/06/EforA_Solar_Appliance_Technology_Brief_Refrigerators_June2021.pdf ; field vs lab +124% [snippet]: https://www.cleanenergyministerial.org/sites/default/files/documents/4_global_leap-refrigerator-field-testing.pdf
- **S14** Clements, A., McCulloch, M. "Time series lighting electricity data for rural households using Solar Nano-grids in Kenya." Mendeley Data, 2019. 3 x 3 W DC LED, 51 households. https://data.mendeley.com/datasets/4yv37hngp6/1
- **S15** Lighting Global. "Standardized Specifications Sheets guidelines" (basic phone = 3.7 Wh battery), 2019 [snippet]. https://www.lightingglobal.org/wp-content/uploads/2019/03/LG-SSS_Guildelines_20190415.pdf
- **S16** Smartphone wall energy per charge (Pixel 4, 14.26 Wh) [snippet, non-peer-reviewed]. https://wattcosts.com/blog/cost-to-charge-a-phone/
- **S17** Politecnico di Torino thesis. "Demand flexibility in interconnected minigrids in Nigeria" (iron 750-1200 W; irons and pumps drive household peaks) [snippet]. https://webthesis.biblio.polito.it/37300/1/tesi.pdf
- **S18** "Estimating hourly lighting load profiles of rural households in East Africa applying a data-driven characterization of occupant behavior and lighting devices ownership." ScienceDirect, 2021 [snippet]. https://www.sciencedirect.com/science/article/pii/S2352728521000154
- **S19** "Understanding long-term energy use in off-grid solar home systems in sub-Saharan Africa." arXiv 2502.14630, 2025 [snippet]. https://arxiv.org/pdf/2502.14630
