"""Assumed households: what every method uses when a dataset's survey records nothing about a home.

Some datasets (CEEW, the mini-grids, GoiEner) record no members and no appliances. The sampler, the verifier and the
baselines need a roster, and the baselines need an appliance inventory, so each such dataset gets a typical household
of its place and period from national statistics (TYPICAL, with sources), never from its meters:
- roster: the mean household size of the place, split into adults and children by the share of people under 15. Every
  method (ours, CREST, survey rules, fixed timetable, WattCouncil) gets the same roster, and the planner is told it is
  an assumption;
- devices: the appliances that at least half of comparable homes own (the same rule the country card gives the
  planner), and light points. Only the baselines get them as if recorded, because they cannot infer anything; our
  planner and WattCouncil get no devices and decide ownership themselves from the card and their own knowledge.
Recorded facts always win: a household with recorded members or devices keeps them.

Where the areas of a dataset differ strongly, its TYPICAL entry has "by_region": {Household.region: entry}, each a full
entry of the same form; a region without one uses the dataset-level values (typical() picks the entry).

ECD-UY (Uruguay): no home records its members; one entry per card area (department), from INE ECH 2019 microdata. CAMSL
(Tokyo): trial homes record residents and dwelling type, so only their devices and light points come from here, one
entry per dwelling type and size ("by_home").
DELM (South Africa): only the site and the years metered are recorded; one entry per site (by_region), centred on about
2009, Census 2001/2011 ward tables and national surveys.

Mini-grids (minigrid_ke, minigrid_ng), from the country cards KE and NG and their reports, one entry per card stratum:
- people = the mean size rounded (half up); children = size x under-15 share, rounded, with the unrounded mean;
- DECISION: devices follow the card's Default lines, so planner and baselines start from the same shares. One default is
  under half by number: Ozuzu TV (45%, 40-57, card default 1). All card shares are the reports' inference for connected
  homes, not surveys of them (weak); no meter value is used;
- DECISION: the Nigerian fan (standing or ceiling not stated) is "pedestal_fan", the fan with a mini-grid (MG) row;
- ASSUMPTION: one phone_charger per phone; a radio counts as a mains radio though the card says it is often on battery;
- the refugee roster uses card lines marked {P} (2018-19 household surveys of the same settlements): a prior only.
"""
from pvs.data.schema import Member

TYPICAL = {
    "ceew": {
        "adults": 3, "children": 2,
        "devices": {"ceiling_fan": 2, "tv": 1, "set_top_box": 1, "fridge": 1, "air_cooler": 1, "phone_charger": 2},
        "light_points": 5,
        "place": "urban Uttar Pradesh",
        "source": ("NFHS-5 Uttar Pradesh 2019-21: mean household size 5.2, 31% of people under 15; household possessions, "
                   "UP urban: electric fan 94.8%, TV 78.7%, mobile phone 97.3%, refrigerator 60.2%, air conditioner or "
                   "cooler 52.8% (mostly coolers), washing machine 43.7%, water pump 25.1%, computer 15.7% "
                   "(https://dhsprogram.com/pubs/pdf/FR374/FR374_UttarPradesh.pdf, Table 7); about 2 fans per home and "
                   "2 smartphones per smartphone-owning home (CEEW India Residential Energy Survey 2020); cable or DTH "
                   "carried 98% of TV viewing in 2018, so a set-top box per TV; about 4-5 lamps per home (India card)"),
    },
    "goiener": {
        "adults": 2, "children": 0,
        "devices": {"fridge_freezer": 1, "washing_machine": 1, "dishwasher": 1, "electric_hob": 1, "electric_oven": 1,
                    "microwave": 1, "tv": 2, "laptop": 1, "router": 1, "phone_charger": 2},
        "light_points": 22,
        "place": "the Basque Country and Navarre",
        "source": ("INE Encuesta Continua de Hogares 2020: mean household size 2.37 in the Basque Country "
                   "(https://www.ine.es/prensa/ech_2020.pdf), INE household projection 2020-35 base year 2020: 2.38 Basque "
                   "Country, 2.51 Navarre (https://www.ine.es/prensa/ph_2020_2035.pdf); share of people under 15: 13.8% in "
                   "the Basque Country on 1 January 2019 (Eustat, https://en.eustat.eus/elementos/ele0017300/not0017302_i.html), "
                   "and under 16 in 2021: 14.3% Basque Country, 16.2% Navarre (from INE dependency ratios of tables 1454 and "
                   "1455, https://www.ine.es/jaxiT3/Tabla.htm?t=1454); 2.4 people x 14% = 0.3 children, so 2 adults and no "
                   "child. Ownership, INE ECEPOV 2021, main dwellings, Basque Country / Navarre: washing machine 100/99%, "
                   "dishwasher 65/72%, oven 95/96%, microwave 94/93%, ceramic or induction hob 89/91%, tumble dryer 20/23% "
                   "(left out) (https://www.ine.es/jaxi/Tabla.htm?tpx=56776); refrigerator 99.8% and dishwasher 67.3% of "
                   "Basque homes in 2025 (Eustat EMAF, https://es.eustat.eus/elementos/xls0005109_c.csv); television 99.1% "
                   "and computer 72.1% of Basque homes in 2020 (Eustat EMAF, https://en.eustat.eus/elementos/tbl0005111_i.html); "
                   "more than 2 TVs per home with a TV, Spain 2010-11 (IDAE SPAHOUSEC, "
                   "https://www.miteco.gob.es/content/dam/miteco/images/es/rcianalisisconsumosidae_tcm30-178844.pdf); desktop or "
                   "laptop 77.9%, mobile phone 99.5% and broadband 95.9% of homes in Spain 2021 (INE TIC-H, "
                   "https://www.ine.es/prensa/tich_2021.pdf); ASSUMPTION: the computer is a laptop, a broadband home has a "
                   "router, and 2 phones for 2 adults; 21.7 lamps per home in the Atlantic zone (IDAE SPAHOUSEC, "
                   "https://www.idae.es/sites/default/files/estudios_informes_y_estadisticas/Informe_SPAHOUSEC_Basico_logo_Eurostat_negro_FINAL.pdf)"),
    },
}


_KE_SOURCE = ("Kenya card and report (pvs/context/cards/KE.md; reports/Kenya mini-grid household electricity card.md). ")
_KE_CENSUS = ("Mean household size, 2019 census: Turkana 5.6, Marsabit 5.8, Homa Bay 4.3, Siaya 3.9, Kajiado 3.5 (Number of "
              "people per household in Kenya, StatsKenya, https://statskenya.co.ke/at-stats-kenya/about/"
              "number-of-people-per-household-in-kenya-map-and-data/42). People under 15, 2019 census (0-14 / total): "
              "Turkana 418,812/926,976 = 45.2%, Marsabit 215,807/459,785 = 46.9%, Kajiado 431,555/1,117,840 = 38.6%, Siaya "
              "410,642/993,183 = 41.3%, Homa Bay 503,989/1,131,950 = 44.5% (City Population, Kenya county pages from the "
              "KNBS census, https://www.citypopulation.de/en/kenya/sub/admin/23__turkana/, 10__marsabit/, 34__kajiado/, "
              "41__siaya/, 43__homa_bay/; a secondary copy). ")
_KE_DEVICES = ("Phones, household ownership, KDHS 2022: Turkana 69.1%, Marsabit 76.7%, Kajiado 94.6%, Siaya 89.6%, Homa Bay "
               "91.4% of homes (Uptake of ICTs using the 2022 Kenya DHS, Communications Authority of Kenya, "
               "https://ca.go.ke/sites/default/files/2024-12/Analytical%20Report%20on%20Uptake%20of%20ICTs%20Using%202022%20"
               "Kenya%20Demographic%20and%20Health%20Survey.pdf). Bulbs: shape from bulbs per solar device, Kenya MTF 2016-18, "
               "median 3 (Multi-Tier Framework microdata, https://microdata.worldbank.org/index.php/catalog/3703/variable/F8/"
               "V1029), split by area an ASSUMPTION of the report. TV 8-35%, fan, fridge, iron, decoder, sound system all "
               "under half of connected homes in every area (report table 'Device shares by area', inference). ")


def _ke(adults, children, lights, phones, place, note, radio=False):
    devices = {"phone_charger": phones, **({"radio": 1} if radio else {})}
    return {"adults": adults, "children": children, "devices": devices, "light_points": lights, "place": place,
            "source": note + " " + _KE_SOURCE + _KE_CENSUS + _KE_DEVICES}


_KE_REFUGEE = _ke(3, 3, 2, 2, "a refugee settlement in Turkana, Kenya",
                  "Mean size Kakuma 6.3 (2019), Kalobeyei 5.8 (2018), so 6; dependency ratio 1.2 = at most 55% dependants, taken "
                  "as under 15: 6 x 55% = 3.3, so 3 children; card 2-3 adults (Kakuma Socioeconomic Survey 2019, UNHCR and World "
                  "Bank, https://data.unhcr.org/en/documents/download/85273; Kalobeyei Socioeconomic Profile 2018, World Bank and "
                  "UNHCR, https://documents1.worldbank.org/curated/en/982811613626800238/pdf/Understanding-the-Socio-Economic-"
                  "Conditions-of-Refugees-in-Kalobeyei-Kenya-Results-from-the-2018-Kalobeyei-Socioeconomic-Profile-Survey.pdf). "
                  "Card defaults: 2 LED bulbs, 2 phones (95% of homes); radio 20%, TV 25% left out.")
_KE_TOWN = _ke(3, 2, 3, 2, "a small town in Turkana, Kenya",
               "Card: 5 people (weak; census county 5.6, KIHBS 2015/16 4.4); 5 x 45.2% = 2.3 children. Card defaults: 3 LED "
               "bulbs, 2 phones (97%); radio 35%, TV 35% left out.")
_KE_VILLAGE = _ke(3, 3, 2, 1, "rural Turkana, Kenya",
                  "Census 5.6 (card 5-6; KIHBS 2015/16 4.4 is a conflict), so 6; 5.6 x 45.2% = 2.5, so 3 children. Card defaults: "
                  "2 LED bulbs, 1 phone (70-85%); radio 15%, TV 8% left out.")
_KE_MARSABIT = _ke(3, 3, 2, 2, "rural Marsabit, Kenya",
                   "Census 5.8, so 6; 5.8 x 46.9% = 2.7, so 3 children. Card defaults: 2 LED bulbs, phones 85% (1, or 2 with "
                   "5+ people, so 2); radio 25%, TV 15% left out.")
_KE_KAJIADO = _ke(2, 2, 3, 2, "rural Kajiado, Kenya",
                  "DECISION: 4 people, between the county mean 3.5 (includes lone workers) and the card's 4-5 for a Maasai "
                  "family; 4 x 38.6% = 1.5, so 2 children. Card defaults: 3 LED bulbs, 2 phones (96%), 1 radio (50%); TV 35% "
                  "left out.", radio=True)
_KE_LAKE = _ke(2, 2, 3, 2, "the Lake Victoria shore of Kenya",
               "Homa Bay 4.3 and Siaya 3.9, so 4 (card: family 4-5); 4.1 x 43% = 1.8, so 2 children. Card defaults: 3 LED "
               "bulbs, 2 phones (95%), 1 radio (55%); TV 35% left out.", radio=True)

_NG_SOURCE = ("Nigeria card and report (pvs/context/cards/NG.md; reports/Nigeria mini-grid household electricity card.md). Mean "
              "household size 2024 / 2021: Bayelsa 4.1 / 4.35, Rivers 3.6 / 4.0, Cross River 3.3 / 3.7 (Nigeria DHS 2023-24, "
              "https://dhsprogram.com/pubs/pdf/FR395/FR395.pdf; MICS 2021, https://www.unicef.org/nigeria/media/6316/file/"
              "2021%20MICS%20full%20report%20.pdf); people under 15, South South 35.5% (GHS-Panel Wave 5 2023-24, NBS, "
              "https://nigerianstat.gov.ng/pdfuploads/GHS-Panel%20Wave%205%20-%20Survey%20Report.pdf; no state figure). "
              "Connected homes (report table A2, inference): phone charger 90-95+%, TV Bayelsa 50%, Ozuzu 45%, Emereoke 50%, "
              "Cross River 35%; fan 60 / 60 / 60 / 40%; radio 30-40%, fridge 8-20%, iron 13-28%, decoder at most 20%. State "
              "ownership, MICS 2021, Bayelsa / Rivers / Cross River: TV 42.5 / 57.2 / 22.9%, fan 48.4 / 66.8 / 25.9%. Bulbs: "
              "median 4 / 5 / 8 in the low / middle / high spending third, 2 chargers per home (PeopleSuN household survey 2021 "
              "microdata, https://doi.org/10.7910/DVN/GTNEJD, unweighted own tabulation). ")


def _ng(adults, children, lights, extra, place, note):
    return {"adults": adults, "children": children, "devices": {"phone_charger": 2, **extra}, "light_points": lights,
            "place": place, "source": note + " " + _NG_SOURCE}


_NG_TV_FAN = {"tv": 1, "pedestal_fan": 1}
_NG_BAYELSA = _ng(2, 2, 5, _NG_TV_FAN, "rural Bayelsa, Nigeria",
                  "4.2 x 35.5% = 1.5, so 4 people, 2 of them children. Card defaults: 5 bulbs, 2 phones, 1 TV, 1 fan.")
_NG_RIVERS = _ng(3, 1, 5, _NG_TV_FAN, "rural Rivers and eastern delta, Nigeria",
                 "3.8 x 35.5% = 1.3, so 4 people, 1 child. Card defaults: 5 bulbs, 2 phones, 1 TV, 1 fan (TV 45% at Ozuzu: the "
                 "card default is followed). Emereoke is in Akwa Ibom; the card treats it with this area.")
_NG_CROSS_RIVER = _ng(3, 1, 4, {}, "rural Cross River, Nigeria",
                      "3.5 x 35.5% = 1.2, so 4 people (half up), 1 child. Card defaults: 4 bulbs, 2 phones; no TV (35%) or fan "
                      "(40%).")
_BAYELSA_SITES = ("Akipelai", "Oloibiri", "Emakalakala")
TYPICAL["minigrid_ke"] = {
    **_ke(3, 2, 2, 2, "rural Kenya near Lake Turkana or Lake Victoria",
          "Fallback for a site without its own entry (none at present): mean of the six areas below, 5.2 people x 45% = 2.3; "
          "card [all] default 2 LED bulbs, 1-2 phones."),
    "by_region": {**dict.fromkeys(("Kalobeyei Settlement", "Kakuma 3 - Okapi"), _KE_REFUGEE), "Kalobeyei Town": _KE_TOWN,
                  **dict.fromkeys(("Kangitan Kori", "Kapelbok", "Katiko", "Locheremoit", "Lomekwi", "Lorengelup", "Nakukulas"),
                                  _KE_VILLAGE),
                  "Ngurunit": _KE_MARSABIT, "Olkiramatian": _KE_KAJIADO,
                  **dict.fromkeys(("Ndeda", "Oyamo", "Ringiti"), _KE_LAKE)}}
TYPICAL["minigrid_ng"] = {
    **_ng(2, 2, 5, {}, "rural South South Nigeria",
          "Fallback for a site without its own entry (none at present): South South mean size 4.4 x 35.5% = 1.6; TV 47.1% and "
          "fan 48.6% of South South homes are under half (GHS-Panel Wave 5)."),
    "by_region": {**dict.fromkeys(_BAYELSA_SITES, _NG_BAYELSA), **dict.fromkeys(("Ozuzu", "Emereoke"), _NG_RIVERS),
                  **dict.fromkeys(("Ekong Anaku", "Balep", "Bendeghe-Afi", "Opu"), _NG_CROSS_RIVER)}}


# ECD-UY: one entry per area of departments, keyed by Household.region (department name).
# - people 15+ and children under 15 are rounded separately from their means (DECISION; the mini-grid rule, size first,
#   would give 3+0 in Montevideo); devices: at least half of the area's homes, INE ECH 2019, units rounded;
# - DECISION: radio counts as a mains radio (ECH ownership above half), as in Kenya, though often on battery (low weight);
# - {P}: pedestal_fan and light points rest only on MIEM surveys that may include these customers: a prior only. Without
#   {P}, delete the "pedestal_fan" item of _uy.
_UY_SOURCE = (
    "INE Encuesta Continua de Hogares (ECH) 2019 microdata, own tabulation, surveyed, 42,507 homes, weight pesoano "
    "(http://web.archive.org/web/20210722010345id_/https://www.ine.gub.uy/c/document_library/get_file?"
    "uuid=8c934d2a-ad67-4208-8f21-96989696510e&groupId=10181); all 16 equipment shares equal the published bulletin "
    "(https://www5.ine.gub.uy/documents/Demograf%C3%ADayEESS/PDF/ECH/Bolet%C3%ADn%20t%C3%A9cnico/"
    "Bolet%C3%ADn%20T%C3%A9cnico%20Microdatos%20ECH%202019.pdf). Roster: mean people 15+ and mean children under 15, rounded "
    "separately; [conflict] official ECH weights give 2.82 people per home, a census-consistent re-weighting 2.59 at 2020.0 "
    "[assumption] (Census 2011 2.79, INE Anuario 2020, "
    "https://www5.ine.gub.uy/documents/SEN/Anuario%20Estad%C3%ADstico%20Nacional/Anuario%20Estad%C3%ADstico%202020.pdf; "
    "Census 2023 2.51, Cuadro 5, https://www5.ine.gub.uy/documents/CENSO%202023/Tabulados/Personas/Cuadro_5_CAR_2023.xlsx). "
    "Device rule: at least half of the area's homes; 2 TVs where half have two. geyser = calefon or termofon (storage heater), "
    "96.8% electric {P} 2023 [calc]; laptop = any computer, Ceibal school laptops included [assumption]; one router per "
    "fixed-broadband home [assumption]; one charger per mobile phone user; radio = any working radio, often on battery (low "
    "weight); {P} pedestal_fan: 63.9% of homes, 0.99 per home, country 2023, no area figure (MIEM-DNE, Balance de Energia Util "
    "Sector Residencial 2023, n = 1,871, https://www.gub.uy/ministerio-industria-energia-mineria/sites/"
    "ministerio-industria-energia-mineria/files/2026-08/Informe%20BNEU%20residencial%202023.pdf). {P} Light points: 10.3 lamps "
    "per home 2013 by region (MIEM-DNE lighting survey, n = 1,800, https://www.gub.uy/ministerio-industria-energia-mineria/"
    "sites/ministerio-industria-energia-mineria/files/documentos/publicaciones/informe_enuesta_iluminacion_2013.pdf) and 9.3 in "
    "2023 (same 2023 survey), interpolated to 2019.5 [assumption]; mix LED 39, CFL 46, incandescent 10, tube 3, halogen 2%. "
    "Left out, under half of homes, country: own (not Ceibal) computer 49.1%, air conditioner 42.7% (in only for the littoral), "
    "clothes dryer 9.2%, instantaneous heater or electric shower 8.3%, electric cooking 4.6%, dishwasher 3.8% (ECH 2019); hair "
    "dryer 36.7%, kettle 30.5%, vacuum 22.2%, iron 14.7%, freezer 13.2%, toaster 13.4% {P} 2023; electric oven about 25% {P} "
    "2013; set-top box 33.9% {P} 2023 (pay TV 65.4%, ECH 2019). ")

def _uy(adults, children, tvs, lights, place, note, router=True, ac=False):
    devices = {"fridge_freezer": 1, "washing_machine": 1, "microwave": 1, "geyser": 1, "tv": tvs, "laptop": 1,
               **({"router": 1} if router else {}), "phone_charger": 2, **({"air_conditioner": 1} if ac else {}),
               "pedestal_fan": 1, "radio": 1}
    return {"adults": adults, "children": children, "devices": devices, "light_points": lights, "place": place,
            "source": note + " " + _UY_SOURCE}

_UY_MONTEVIDEO = _uy(2, 0, 2, 10, "Montevideo, Uruguay",
                     "ECH 2019, n = 15,628: 2.210 people 15+ and 0.494 under 15 per home (census-consistent 2.052 and 0.453 "
                     "[assumption]). Homes with refrigerator 98.7%, washing machine 88.2%, microwave 74.3%, storage heater 93.0%, "
                     "TV 96.7% (mean 1.83, two or more 60.3%), computer 74.6%, fixed broadband 74.4%, radio 74.9%; 2.15 mobile "
                     "users; air conditioner 43.4% left out; 10.1 lamps {P}.")
_UY_METRO = _uy(2, 1, 2, 10, "Canelones and San Jose, Uruguay",
                "ECH 2019, n = 7,851: 2.317 people 15+ and 0.595 under 15 per home (census-consistent 2.115 and 0.537 "
                "[assumption]). Homes with refrigerator 98.7%, washing machine 87.4%, microwave 64.7%, storage heater 90.1%, TV "
                "97.0% (mean 1.66, two or more 50.5%), computer 67.1%, fixed broadband 61.9%, radio 78.2%; 2.26 mobile users; air "
                "conditioner 40.6% left out; 9.5 lamps {P} (9.52).")
_UY_EAST_COAST = _uy(2, 0, 2, 9, "Maldonado and Rocha, Uruguay",
                     "ECH 2019, n = 3,434: 2.166 people 15+ and 0.528 under 15 per home (census-consistent 1.986 and 0.479 "
                     "[assumption], mean of both 0.50): DECISION no child, borderline (median home 2 people, 31-35% of homes "
                     "with a child, about 37% of likely customers are second homes [assumption]). Homes with refrigerator 98.4%, "
                     "washing machine 85.7%, microwave 61.5%, storage heater 89.8%, TV 95.8% (mean 1.65, two or more 52.8%), "
                     "computer 60.9%, fixed broadband 57.2%, radio 62.3%; 2.13 mobile users; air conditioner 35.3% left out; 9.5 "
                     "lamps {P} (9.46).")
_UY_LITTORAL = _uy(2, 1, 1, 9, "the littoral of Uruguay (Colonia, Soriano, Rio Negro, Paysandu, Salto)",
                   "ECH 2019, n = 6,802: 2.334 people 15+ and 0.661 under 15 per home (census-consistent 2.139 and 0.596 "
                   "[assumption]). Homes with refrigerator 98.2%, washing machine 82.1%, microwave 57.2%, storage heater 89.5%, TV "
                   "95.6% (mean 1.46, two or more 38.9%), computer 65.4%, fixed broadband 51.7%, radio 76.2%, air conditioner "
                   "54.0% (0.83 units); 2.19 mobile users; 9.5 lamps {P} (9.47).", ac=True)
_UY_NORTH = _uy(2, 1, 1, 9, "northern Uruguay (Artigas, Rivera, Tacuarembo, Cerro Largo)",
                "ECH 2019, n = 5,042: 2.331 people 15+ and 0.643 under 15 per home (census-consistent 2.137 and 0.586 "
                "[assumption]). Homes with refrigerator 98.1%, washing machine 76.7%, microwave 53.7%, storage heater 52.3% "
                "(instantaneous 40.1%; Rivera 22.4% and 74.3%), TV 96.0% (mean 1.52, two or more 44.4%), computer 58.6%, radio "
                "86.5%; 2.16 mobile users; fixed broadband 45.2%, so no router; air conditioner 37.1% left out; 8.6 lamps {P}.",
                router=False)
_UY_CENTRE = _uy(2, 1, 1, 9, "central Uruguay (Durazno, Flores, Florida, Lavalleja, Treinta y Tres)",
                 "ECH 2019, n = 3,750: 2.232 people 15+ and 0.570 under 15 per home (census-consistent 2.047 and 0.513 "
                 "[assumption]; the child is weak). Homes with refrigerator 98.0%, washing machine 82.7%, microwave 59.8%, storage "
                 "heater 88.0%, TV 93.2% (mean 1.53, two or more 44.7%), computer 62.1%, fixed broadband 52.6%, radio 80.8%; 2.15 "
                 "mobile users; air conditioner 38.3% left out; 9.4 lamps {P}.")
TYPICAL["ecd_uy"] = {
    **_uy(2, 1, 2, 10, "Uruguay",
          "Fallback for a home without a department (none expected). ECH 2019, n = 42,507: 2.259 people 15+ and 0.560 under 15 per "
          "home (census-consistent 2.079 and 0.510 [assumption]; the child is weak). Homes with refrigerator 98.5%, washing machine "
          "85.4%, microwave 65.9%, storage heater 87.3%, TV 96.2% (mean 1.68, two or more 52.0%), computer 68.2%, fixed broadband "
          "62.8%, radio 76.3%; 2.18 mobile users; air conditioner 42.7% left out; 9.65 lamps {P}."),
    "by_region": {**dict.fromkeys(("Montevideo",), _UY_MONTEVIDEO),
                  **dict.fromkeys(("Canelones", "San Jose"), _UY_METRO),
                  **dict.fromkeys(("Maldonado", "Rocha"), _UY_EAST_COAST),
                  **dict.fromkeys(("Colonia", "Soriano", "Rio Negro", "Paysandu", "Salto"), _UY_LITTORAL),
                  **dict.fromkeys(("Artigas", "Rivera", "Tacuarembo", "Cerro Largo"), _UY_NORTH),
                  **dict.fromkeys(("Durazno", "Flores", "Florida", "Lavalleja", "Treinta y Tres"), _UY_CENTRE)}}
# Rivera: an electric shower instead of the storage heater (ECH 2019, n = 1,499: instantaneous 74.3%, storage heater
# 22.4%; CEPAL 2022 over 70%), the only department with an entry of its own
TYPICAL["ecd_uy"]["by_region"]["Rivera"] = {
    **_UY_NORTH, "devices": {**{k: n for k, n in _UY_NORTH["devices"].items() if k != "geyser"}, "electric_shower": 1},
    "source": "Rivera: electric shower, not a storage heater (ECH 2019 department shares). " + _UY_NORTH["source"]}


# CAMSL trial homes: one entry per dwelling type and residents (5 = 5 or more),
# keyed "by_home"; trial homes record their residents, so only the devices and light points are used. Adults are 15 and over, children under 15; every per-cell integer is an ASSUMPTION.
_JP_ROSTER = ("Roster: ASSUMPTION, per-cell integers on means modelled from Tokyo margins: 2015 census family type by dwelling "
              "type (table 24-1, https://www.e-stat.go.jp/stat-search/file-download?statInfId=000031474094&fileKind=1), "
              "family type by size (table 11, https://www.e-stat.go.jp/stat-search/file-download?statInfId=000031474075"
              "&fileKind=1), members under 18 by size (table 9, "
              "https://www.e-stat.go.jp/stat-search/file-download?statInfId=000031474073&fileKind=1) and the 2018 Housing and "
              "Land Survey dwelling type by size (table 77-1, "
              "https://www.e-stat.go.jp/stat-search/file-download?statInfId=000031865802&fileKind=0); mean size 1.99, 11.4% of "
              "private-household members under 15 (census 2015). ")
_JP_OWN = ("Ownership: Ministry of the Environment survey of household CO2 emissions FY2017, Kanto-Koshin, 1,610 homes "
           "(appliances end August 2017, heating end February 2018), table 2-1 "
           "https://www.e-stat.go.jp/stat-search/file-download?statInfId=000031788218&fileKind=0 , table 2-2 "
           "https://www.e-stat.go.jp/stat-search/file-download?statInfId=000031788219&fileKind=0 , table 2-4 (sizes) "
           "https://www.e-stat.go.jp/stat-search/file-download?statInfId=000031788221&fileKind=0 , table 2-5 "
           "https://www.e-stat.go.jp/stat-search/file-download?statInfId=000031788222&fileKind=0 , table 3-1 "
           "https://www.e-stat.go.jp/stat-search/file-download?statInfId=000031788224&fileKind=0 ; the published strata are "
           "dwelling type by one or two-or-more persons and 1, 2, 3 and 4+ persons, so the cells are ASSUMPTION (additive "
           "estimate); Kanto-Koshin is a proxy for Tokyo; small appliances from a national internet panel, February 2018, "
           "n 3,628 (https://www.planet-van.co.jp/pdf/fromplanet/fromplanet_82.pdf: hair dryer 81.0%, iron 72.6%, toaster "
           "61.3%, fan 83.7%, oven or oven-microwave 54.4%, no strata); vacuum cleaner 93.1% of Tokyo homes 2014 (table 28, "
           "https://www.e-stat.go.jp/stat-search/file-download?statInfId=000030780040&fileKind=0); fixed phone and console "
           "shares by residents (MIC 2017, table 7, https://www.e-stat.go.jp/stat-search/file-download?statInfId=000031702391"
           "&fileKind=1); phone counts MIC 2017 (table 10, https://www.e-stat.go.jp/stat-search/file-download?statInfId="
           "000031702394&fileKind=1) and Cabinet Office March 2018 (table 6, https://www.e-stat.go.jp/stat-search/"
           "file-download?statInfId=000031690743&fileKind=1), ASSUMPTION for chargers. ")
_JP_LIGHT = ("Light points: ASSUMPTION, AKARI 2022 points by dwelling and floor area "
             "(https://akarinohi.jp/outline/pdf/2022enquete.pdf) on the survey's mean floor areas (table 1, "
             "https://www.e-stat.go.jp/stat-search/file-download?statInfId=000031788217&fileKind=0). ")
_JP_BASE = {"washing_machine": 1, "microwave": 1, "electric_oven": 1, "rice_cooker": 1, "toaster": 1, "laptop": 1,
            "recorder": 1, "router": 1, "vacuum": 1, "hair_dryer": 1, "iron": 1, "gas_boiler_aux": 1}
_JP_DET = {"fridge_freezer": 1, "air_conditioner_large": 1, "heated_toilet_seat": 1, "kettle": 1, "electric_carpet": 1}
_JP_FLAT = {"fridge_freezer": 1, "air_conditioner_large": 1, "air_conditioner": 1, "heated_toilet_seat": 1, "pedestal_fan": 1}


def _jp(adults, children, lights, place, note, devices):
    return {"adults": adults, "children": children, "devices": {**_JP_BASE, **devices}, "light_points": lights,
            "place": place, "source": note + " " + _JP_ROSTER + _JP_OWN + _JP_LIGHT}


_JP_HOMES = {
    ("detached", 1): _jp(1, 0, 20, "a detached house in Tokyo with 1 resident",
                         "Detached, 1: 65-73% are people of 65+ living alone; kettle or thermo pot 54% (combined class, "
                         "kettle the majority member); electric carpet or kotatsu 60% (city class 1 detached 51.6%).",
                         {**_JP_DET, "air_conditioner": 1, "tv": 1, "pedestal_fan": 1, "phone_charger": 1}),
    ("detached", 2): _jp(2, 0, 20, "a detached house in Tokyo with 2 residents",
                         "Detached, 2: a couple in 73-77%; kettle or thermo pot 50% (fragile); electric carpet or kotatsu "
                         "59% (city class 1 detached 51.6%).",
                         {**_JP_DET, "air_conditioner": 2, "tv": 2, "pedestal_fan": 2, "phone_charger": 2,
                          "landline_phone": 1}),
    ("detached", 3): _jp(3, 0, 20, "a detached house in Tokyo with 3 residents",
                         "Detached, 3: mean 0.25 under 15, so none; kettle or thermo pot 59%; electric carpet or kotatsu "
                         "58% (city class 1 detached 51.6%).",
                         {**_JP_DET, "air_conditioner": 2, "tv": 2, "pedestal_fan": 2, "phone_charger": 2,
                          "landline_phone": 1}),
    ("detached", 4): _jp(3, 1, 21, "a detached house in Tokyo with 4 residents",
                         "Detached, 4: mean 0.79 under 15 (mean-preserving {3, 1}, about 10% of such homes; none under 15 "
                         "about 54%, two about 36%: fragile); kettle or thermo pot 54%; electric carpet or kotatsu 55%.",
                         {**_JP_DET, "air_conditioner": 2, "tv": 2, "heated_toilet_seat": 2, "pedestal_fan": 2,
                          "phone_charger": 3, "landline_phone": 1, "games_console": 1}),
    ("detached", 5): _jp(4, 1, 21, "a detached house in Tokyo with 5 or more residents",
                         "Detached, 5+: mean 1.43 under 15 (1.37 for exactly 5); ownership of the 4+ class is used; kettle "
                         "or thermo pot 54%; electric carpet or kotatsu 55%.",
                         {**_JP_DET, "air_conditioner": 2, "tv": 2, "heated_toilet_seat": 2, "pedestal_fan": 2,
                          "phone_charger": 3, "landline_phone": 1, "games_console": 1}),
    ("apartment", 1): _jp(1, 0, 9, "a flat in Tokyo with 1 resident",
                          "Flat, 1: working-age single (54% aged 30-64); washlet 42%, kettle or thermo pot 41%, electric "
                          "carpet or kotatsu 43%: all under half, left out; first refrigerator mean 239 L.",
                          {"fridge": 1, "air_conditioner": 1, "tv_small": 1, "pedestal_fan": 1, "phone_charger": 1}),
    ("apartment", 2): _jp(2, 0, 13, "a flat in Tokyo with 2 residents",
                          "Flat, 2: a couple in 66-69%; kettle or thermo pot 48% and electric carpet or kotatsu 50% left out.",
                          {**_JP_FLAT, "tv": 1, "phone_charger": 2, "landline_phone": 1}),
    ("apartment", 3): _jp(2, 1, 14, "a flat in Tokyo with 3 residents",
                          "Flat, 3: mean 0.58 under 15, so 1; kettle or thermo pot 57%; electric carpet or kotatsu 49% left out.",
                          {**_JP_FLAT, "tv": 2, "kettle": 1, "phone_charger": 2, "landline_phone": 1}),
    ("apartment", 4): _jp(2, 2, 14, "a flat in Tokyo with 4 residents",
                          "Flat, 4: two under 15 in 56%, one 16%, none 28% (modal; mean 1.27 rounds to 1 = {3, 1}: fragile); "
                          "kettle or thermo pot 52%; electric carpet or kotatsu 46% left out.",
                          {**_JP_FLAT, "tv": 2, "kettle": 1, "phone_charger": 3, "landline_phone": 1, "games_console": 1}),
    ("apartment", 5): _jp(3, 2, 14, "a flat in Tokyo with 5 or more residents",
                          "Flat, 5+: mean 1.88 under 15; ownership of the 4+ class is used; kettle or thermo pot 52%.",
                          {**_JP_FLAT, "tv": 2, "kettle": 1, "phone_charger": 3, "landline_phone": 1, "games_console": 1}),
}
TYPICAL["camsl"] = {
    **_jp(2, 0, 14, "Tokyo",
          "Whole sample: mean size 1.99, 11.4% under 15 (0.23), so 2 adults and no child; devices the All column of the same "
          "survey (kettle or thermo pot 49.9%: under half; electric carpet or kotatsu 44.5% in city class 1: left out); "
          "light points for the Tokyo mix of dwellings (13-14).",
          {"fridge_freezer": 1, "air_conditioner_large": 1, "air_conditioner": 1, "tv": 2, "heated_toilet_seat": 1,
           "pedestal_fan": 1, "phone_charger": 2, "landline_phone": 1}),
    "by_home": _JP_HOMES}


# DELM South Africa: one entry per site, keyed by Household.region (site name); only the site
# and the years metered (2004-2014) are recorded, so every entry is centred on about 2009 (mean of 2007 and 2011).
# - people 15+ and under 15 per electrified home are rounded separately (DECISION); Greenturf (Mitchells Plain or Hanover
#   Park) and Ga-Nkoane (Leboeng or Ga-Nkoana) take what holds for both candidate places, Ga-Luka the census tenant home;
# - devices: at least half of the site's electrified homes on the mean of 2007 and 2011; one unit each, no source counts units;
# - DECISION: plugin_heater where the GHS-scaled share of homes heating with electricity reaches half, alike for all sites;
# - DECISION: radio counts as a mains radio (census ownership above half), though often on battery (low weight);
# - ASSUMPTION: toaster and hair_dryer (suburbs only), 2 phone chargers, kettle and iron in villages, all light points.
# Without the new key "hotplate" set _ZA_HOTPLATE = ("electric_hob",); landline_phone and radio need their ZA rows.
_ZA_SOURCE = (
    "Roster: people 15+ and under 15 per electrified home, rounded separately, mean of 2007 [assumption: straight line between "
    "the censuses] and Census 2011 by place, enumerated (https://census2011.adrianfrith.com/ , "
    "https://census2001.adrianfrith.com/ ), x persons per electric-lit home over persons per home of the site's wards [calc] "
    "(https://github.com/OpenUpSA/wazimap-za/tree/d7a577c3eb7b1187d28419ed2577ae56fa6e9125/sql/census). Ownership: Census 2011 "
    "ward tables per electrified home, enumerated (https://github.com/OpenUpSA/wazimap-za/tree/"
    "2cc82c3e32a1f14daec28416355344fcbfb7a370/sql/census), scaled to 2007 with the Community Survey 2007 and Census 2011 of the "
    "province (https://www.statssa.gov.za/census/census_2011/census_products/Provinces%20at%20a%20glance%2016%20Nov%202012%20"
    "corrected.pdf), DVD x 0.74 and satellite TV x 0.5 (suburbs x 0.90 and x 0.8) [assumption]; pairs a / b are 2007 / 2011; rule: "
    "at least half on their mean. Cooker type, microwave, hi-fi: AMPS 2009, household decision makers by radio station, "
    "n = 17,733 (http://web.archive.org/web/2010id_/http://www.saarf.co.za:80/AMPS/technicalreports/AMPS%202009AB/Data%20files/"
    "Amps/Tot-b03.pdf), carried to the site [assumption]. Geyser: LSM 5 8%, LSM 6 44%, LSM 7 85%, LSM 8 97% (chart, "
    "https://eta-publications.lbl.gov/sites/default/files/south_africa_country_study_lbnl_report_final.pdf); per mains-lit home "
    "2014 10% (Limpopo) to 51% (Western Cape) (GHS 2014, https://www.statssa.gov.za/publications/P0318/P03182014.pdf). Heater: "
    "ward share of homes heating with electricity (Census 2011) x GHS 2012 / Census 2011 of the province [calc] "
    "(https://www.statssa.gov.za/publications/Report-03-18-04/Report-03-18-042012.pdf); [conflict] the Census is the upper bound, "
    "GHS 2014 lower, and 7% of LSM 5-8 homes owned a heater in 2012 "
    "(https://openjicareport.jica.go.jp/pdf/12087292_02.pdf). Kettle 71% of connected rural KwaZulu-Natal homes, 2001-2024 pooled "
    "(https://data.ahri.org/index.php/catalog/1183/download/6786); iron 62.5% and kettle 55% of Ivory Park homes 1995 "
    "(https://open.uct.ac.za/bitstreams/52f696b4-3435-4e79-b7e8-44a4fc9e2a11/download); villages also {P}: iron 66%, kettle 41% "
    "in 2001-02 (https://open.uct.ac.za/bitstreams/d96f8a18-cc71-40c3-95b7-e48d83e6fcc6/download). Two chargers: a cell phone in "
    "70.4% of homes 2005/06, 91.2% 2010/11 (IES, https://www.statssa.gov.za/publications/P0100/P01002011.pdf), one phone per "
    "adult or nearly [assumption]. Radio = any radio. tv 1: no admissible count of sets. Light points [assumption], lamps per home "
    "3.7 in a village (n = 43, https://open.uct.ac.za/bitstreams/f3dbee3b-ceb7-493d-b28e-9303d7f149c0/download), 6 in low-income "
    "and 10 in all electrified homes (https://mg.co.za/article/2006-03-31-new-lamps-for-old ). ")

_ZA_HOTPLATE, _ZA_HOB, _ZA_STOVE = ("hotplate",), ("electric_hob",), ("electric_hob", "electric_oven")
_ZA_FLATS = ("microwave", "geyser", "washing_machine", "dvd_player")
_ZA_SUBURB = _ZA_FLATS + ("set_top_box", "hifi", "desktop_pc", "landline_phone", "vacuum", "toaster", "hair_dryer")


def _za(adults, children, cooker, lights, place, note, *extra):
    devices = {"fridge_freezer": 1, **dict.fromkeys(cooker, 1), "kettle": 1, "iron": 1, "tv": 1, "radio": 1,
               "phone_charger": 2, **dict.fromkeys(extra, 1)}
    return {"adults": adults, "children": children, "devices": devices, "light_points": lights, "place": place + ", South Africa",
            "source": note + " " + _ZA_SOURCE}


_ZA_SITES = {
    "Khayelitsha": _za(2, 1, _ZA_HOTPLATE, 5, "Khayelitsha, a township of Cape Town",
        "2.48 people 15+ and 1.03 under 15 (borderline). Fridge 79 / 78%, TV 89 / 91%, radio 74%, DVD 53 / 72%; hotplate 61%, stove "
        "51% (isiXhosa homes 2009). Left out: microwave about 25 / 50%, washing machine 26 / 28%, satellite TV 7 / 13%, computer "
        "11 / 12%, landline 10 / 8%, geyser about 20%, electric heating 17% (Census 30%).", "dvd_player"),
    "Greenturf": _za(3, 1, _ZA_STOVE, 9, "a Cape Flats suburb of Cape Town",
        "Place uncertain: what holds for Mitchells Plain (3.24 and 1.25) and Hanover Park (3.45 and 1.51), mean 3.35 and 1.38; "
        "alternative 3+2. Mitchells Plain, then Hanover Park: fridge 96 / 95%, 91 / 90%; stove 96%, 93%; TV 94 / 97%, 90 / 92%; "
        "radio 74%, 60%; DVD 60 / 81%, 50 / 68%; washing machine 77 / 84%, 68 / 73%; microwave 85-90% (2009), Coloured homes "
        "67-68%; geyser 85% (LSM 7). Left out: landline 61 / 45%, 40 / 29%; computer 31 / 36%; satellite TV 16 / 32%; vacuum 31%; "
        "electric heating 49% (Census 85%).", *_ZA_FLATS),
    "Westridge": _za(3, 1, _ZA_STOVE, 9, "Mitchells Plain, Cape Town",
        "3.16 people 15+ and 1.02 under 15. Fridge 98 / 97%, stove 97%, TV 96 / 98%, radio 78%, DVD 62 / 84%, washing machine "
        "81 / 88%, landline 75 / 56%, microwave 85-90% (2009), geyser 85% (LSM 7), hi-fi 66-74% (2009; Coloured homes 56% in "
        "2005/06, 38% in 2010/11, borderline). Left out: computer 38 / 43%, satellite TV 19 / 38%, vacuum 42%, freezer 46-49%, "
        "electric heating 48% (Census 84%).", *_ZA_FLATS, "hifi", "landline_phone"),
    "Kabega": _za(2, 0, _ZA_STOVE, 18, "a suburb of Port Elizabeth",
        "2.07 people 15+ and 0.43 under 15 (borderline). Fridge 93 / 99%, stove 98%, TV 90 / 98%, radio 85%, DVD 76 / 84%, washing "
        "machine 91%, vacuum 78%, computer 55 / 65%, satellite TV 46 / 57% (borderline), landline 70 / 57%, geyser 97% (LSM 8). "
        "Left out: freezer 44%, dryer 32% (LSM 9), home internet 30.7%, electric heating 33% (Census 82%).", *_ZA_SUBURB),
    "La Lucia": _za(2, 1, _ZA_STOVE, 18, "a suburb of Durban",
        "2.33 people 15+ and 0.55 under 15 (borderline). Fridge 99 / 97%, stove 96%, TV 91 / 96%, radio 88%, DVD 77 / 86%, washing "
        "machine 90%, vacuum 79%, computer 68 / 80%, satellite TV 67 / 84%, landline 95 / 75%, geyser 97% (LSM 8), electric heating "
        "60% (Census 90%, borderline). Left out: home internet 51.8% in 2011 only, freezer 43-63%, air conditioner 15-16%.",
        *_ZA_SUBURB, "plugin_heater"),
    "Woodhill": _za(3, 1, _ZA_STOVE, 20, "a suburb of Pretoria",
        "2.66 people 15+ and 0.84 under 15. Fridge 97 / 96%, stove 95%, TV 92 / 96%, radio 87%, DVD 78 / 87%, washing machine 88%, "
        "vacuum 75%, computer 67 / 79%, satellite TV 61 / 76%, landline 61 / 44% (borderline), geyser 99% (LSM 9), electric heating "
        "73% (Census 82%). Left out: home internet 39.6%, freezer 47%, dryer 33-42% (65% in LSM 10), air conditioner 19%, pool "
        "below 46%.", *_ZA_SUBURB, "plugin_heater"),
    "Wattville": _za(2, 1, _ZA_HOB, 6, "a township in Ekurhuleni, Gauteng",
        "2.44 people 15+ (borderline) and 0.87 under 15. Fridge 82 / 81%, stove 94%, TV 93 / 97%, radio 95%, DVD 58 / 78%, microwave "
        "40 / 60% (borderline), electric heating 65% (Census 73%). Left out: oven (33% of LSM 5-6), washing machine 33 / 35%, "
        "satellite TV 13 / 25%, geyser about 25%.", "dvd_player", "microwave", "plugin_heater"),
    "Bophelong": _za(2, 1, _ZA_HOB, 6, "a township in Emfuleni, Gauteng",
        "2.27 people 15+ and 0.95 under 15. Fridge 86 / 85%, stove 96%, TV 85 / 89%, radio 77%, DVD 52 / 70%, microwave 40 / 60% "
        "(borderline), electric heating 78% (Census 88%). Left out: washing machine 41 / 45%, satellite TV 13 / 27%, computer "
        "15 / 18%, geyser about 25-40%.", "dvd_player", "microwave", "plugin_heater"),
    "Seloshesa": _za(2, 1, _ZA_HOB, 6, "a township at Thaba Nchu, Free State",
        "2.34 people 15+ and 0.88 under 15. Fridge 80 / 87%, stove 94%, TV 77 / 89%, radio 87%, DVD 50 / 68%. Left out: microwave "
        "35 / 58% (borderline), electric heating 43% (Census 62%), washing machine 24 / 26%, satellite TV 16 / 31%, geyser about "
        "20%.", "dvd_player"),
    "Dipelaneng": _za(2, 1, _ZA_HOB, 6, "a township at Hobhouse, Free State",
        "2.04 people 15+ and 1.14 under 15. Fridge 62 / 67%, stove 90%, TV 60 / 69%, radio 80%. Left out: DVD 42 / 57% (borderline), "
        "microwave 25 / 45%, electric heating 25% (Census 36%), washing machine 16 / 17%, satellite TV 12 / 24%."),
    "Phomolong": _za(2, 1, _ZA_HOB, 6, "a township at Hennenman, Free State",
        "2.45 people 15+ (borderline) and 1.18 under 15. Fridge 76 / 82%, stove 94%, TV 76 / 88%, radio 85%, DVD 51 / 69%, electric "
        "heating 57% (Census 82%, borderline). Left out: microwave 35 / 58% (borderline), washing machine 30 / 32%, satellite TV "
        "11 / 23%.", "dvd_player", "plugin_heater"),
    "Matsulu": _za(3, 1, _ZA_HOB, 5, "a township in the Mpumalanga lowveld",
        "2.65 people 15+ and 1.36 under 15. Fridge 84 / 87%, stove 94%, TV 74 / 83%, radio 75%, DVD 54 / 72%, electric heating 52% "
        "(Census 80%, borderline). Left out: satellite TV 24 / 48%, microwave 30 / 48%, washing machine 15 / 16%, geyser 20%.",
        "dvd_player", "plugin_heater"),
    "Hankey": _za(3, 1, _ZA_HOB, 5, "a small town in the Eastern Cape",
        "2.71 people 15+ and 1.19 under 15. Fridge 68 / 71%, stove 96%, TV 76 / 83%, radio 71%, DVD 43 / 58% (borderline). Left out: "
        "washing machine 40 / 44%, microwave 30 / 45%, satellite TV 9 / 18%, electric heating 24% (Census 59%).", "dvd_player"),
    "Butterworth": _za(2, 1, _ZA_HOTPLATE, 5, "a town in the Eastern Cape",
        "2.15 people 15+ and 0.95 under 15. Fridge 75 / 79%, any stove 95%, hotplate 61% and stove 51% (isiXhosa homes 2009), TV "
        "83 / 90%, radio 91%, DVD 53 / 72%. Left out: microwave 30 / 45%, washing machine 21 / 23%, satellite TV 16 / 31%, electric "
        "heating 19% (Census 48%).", "dvd_player"),
    "Dinokana": _za(3, 2, _ZA_HOB, 4, "a village in North West",
        "2.79 people 15+ and 1.50 under 15 (borderline, alternative 3+1). Fridge 72 / 75%, stove 85%, TV 68 / 78%, radio 75%. Left "
        "out: DVD 41 / 55% (borderline), microwave 25 / 45%, electric heating 42% (Census 65%), washing machine 19 / 20%."),
    "Driekoppies": _za(3, 2, _ZA_HOB, 4, "a village in the Mpumalanga lowveld",
        "3.02 people 15+ and 1.72 under 15. Fridge 82 / 84%, stove 85%, TV 71 / 80%, radio 77%, DVD 53 / 71%, electric heating 52% "
        "(Census 79%, borderline). Left out: satellite TV 29 / 57% (from 2010), microwave 25 / 45%, washing machine 10 / 11%.",
        "dvd_player", "plugin_heater"),
    "Matshana": _za(3, 2, _ZA_HOTPLATE, 4, "a village near Empangeni, KwaZulu-Natal",
        "3.08 people 15+ and 1.54 under 15 (borderline, alternative 3+1). Fridge 82 / 81%, any stove 90%, hotplate 50% and stove 46% "
        "(isiZulu homes 2009), TV 77 / 81%, radio 80%, DVD 47 / 63%, electric heating 55% (Census 82%, borderline). Left out: "
        "microwave 20 / 40%, satellite TV 7 / 15%, washing machine 4 / 5%.", "dvd_player", "plugin_heater"),
    "Peacetown": _za(3, 2, _ZA_HOTPLATE, 4, "a village near Ladysmith, KwaZulu-Natal",
        "3.45 people 15+ (borderline, alternative 4+2) and 1.76 under 15. Fridge 84 / 82%, any stove 85%, hotplate 50% and stove 46% "
        "(isiZulu homes 2009), TV 80 / 84%, radio 87%, DVD 46 / 63%. Left out: electric heating 27% (Census 40%), microwave "
        "20 / 40%, satellite TV 7 / 15%.", "dvd_player"),
    "Vlaklaagte": _za(3, 1, _ZA_HOB, 4, "a village in Thembisile, Mpumalanga",
        "3.00 people 15+ and 1.47 under 15 (borderline, alternative 3+2). Fridge 81 / 83%, stove 86%, TV 75 / 84%, radio 85%, DVD "
        "46 / 62%. Left out: electric heating 45% (Census 69%), washing machine 31 / 33%, microwave 30 / 50%, satellite TV 6 / 12%.",
        "dvd_player"),
    "Ga-Nkoane": _za(2, 1, _ZA_HOTPLATE, 4, "a village in eastern Limpopo",
        "Place uncertain: Leboeng (2.24 and 1.42) or Ga-Nkoana (2.55 and 1.17), mean 2.40 and 1.30; alternatives 3+1 and 2+2. "
        "Ga-Nkoana ward, then Greater Tubatse: fridge 80 / 86%, 75 / 81%; stove 77%, 81%; hotplate 53%, stove 56% (Sepedi homes "
        "2009); TV 71 / 85%, 66 / 79%; radio 70%, 76%; DVD 51 / 69%, 52 / 70%. Left out: satellite TV 18 / 36%, 29 / 57%; microwave "
        "15 / 40%; electric heating 44%, 31%.", "dvd_player"),
    "Ga-Luka": _za(2, 0, _ZA_HOTPLATE, 4, "a mine village at Rustenburg, North West",
        "1.67 people 15+ and 0.36 under 15: a tenant home, low confidence (alternative 2+1, an owner's home; one meter may serve "
        "several tenant rooms). Fridge 53 / 56%, any stove 94%, hotplate [assumption: rooms; Setswana homes 2009 hotplate 45%, stove "
        "60%], TV 67 / 76%, radio 66%, DVD 44 / 60%, electric heating 49-63% (Census 75-97%). Left out: microwave 30 / 50%, "
        "satellite TV 6 / 12%, washing machine 11 / 12%.", "dvd_player", "plugin_heater")}
TYPICAL["delm_za"] = {
    **_za(3, 1, _ZA_HOB, 7, "a township or village",
          "Fallback for a home without its own site entry (none expected): mean of the 21 sites 2.60 people 15+ and 1.12 under 15; "
          "devices that enter at half or more of the sites; South Africa per electrified home 2011: fridge 81%, stove 91%, TV 88%, "
          "radio 80%, DVD 70%, washing machine 37%; electric heating 49% (GHS 2012).", "dvd_player"),
    "by_region": _ZA_SITES}


def typical(household):
    """The household's TYPICAL entry: its dwelling type and size's where the dataset has "by_home" (CAMSL), else its
    region's where the dataset has one, else the dataset's (None without one)."""
    entry = TYPICAL.get(household.dataset)
    if entry is None:
        return None
    home = (household.dwelling.type, min(household.n_people or 0, 5))
    if home in entry.get("by_home", {}):
        return entry["by_home"][home]
    return entry.get("by_region", {}).get(household.region, entry)


def assumed(household):
    """True when the household's members were not recorded and a typical roster applies."""
    return not household.members and household.dataset in TYPICAL


def complete(household, devices=True):
    """The household with the typical roster (and, with devices=True, the typical inventory and light points) filled
    in where its survey recorded nothing. Unchanged for households with recorded members or datasets without TYPICAL."""
    if household.dataset not in TYPICAL:
        return household
    home = typical(household)
    data = household.model_copy(deep=True)
    if not data.members:
        data.members = ([Member(id=f"A{i + 1}", group="adult", note="assumed") for i in range(home["adults"])]
                        + [Member(id=f"C{i + 1}", group="child", note="assumed") for i in range(home["children"])])
        data.n_people = len(data.members)
        data.facts = list(data.facts) + [
            f"household members not recorded: assume the typical household of {home['place']} (national statistics): "
            f"{home['adults']} adults and {home['children']} children; ages, jobs and routines are unknown"]
        data.meta = {**data.meta, "assumed_roster": True}
    if devices:
        data.devices = {**home["devices"], **data.devices}
        if data.light_points is None:
            data.light_points = home["light_points"]
        data.meta = {**data.meta, "assumed_devices": sorted(set(home["devices"]) - set(household.devices))}
    return data
