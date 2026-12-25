"""Hourly weather for every dataset location: ERA5 reanalysis through the Open-Meteo archive API (CC BY 4.0).

One file per location, data/processed/weather/<name>.parquet, in UTC: temperature_c, ghi_wm2 (mean shortwave
irradiance over the preceding hour), humidity_pct, wind_ms. The same source is used for every region, so no region gets
better weather data than another.

    python -m pvs.data.weather            # fetch every location in LOCATIONS that is missing
"""
import json
import time

import pandas as pd
import requests

from pvs.paths import PROCESSED

OUT = PROCESSED / "weather"
API = "https://archive-api.open-meteo.com/v1/archive"
VARIABLES = {"temperature_2m": "temperature_c", "shortwave_radiation": "ghi_wm2", "relative_humidity_2m": "humidity_pct",
             "diffuse_radiation": "dhi_wm2", "direct_radiation": "direct_wm2",
             "wind_speed_10m": "wind_ms"}
# name -> (latitude, longitude, first date, last date)
LOCATIONS = {
    "dublin": (53.35, -6.26, "2009-07-01", "2010-12-31"),
    "edinburgh": (55.95, -3.19, "2016-07-01", "2018-07-31"),
    # IDEAL (pvs/data/ideal.py): council-area centroids, approximate; Kirkcaldy stands for south Fife
    "midlothian": (55.83, -3.11, "2016-07-01", "2018-07-31"),
    "west_lothian": (55.91, -3.55, "2016-07-01", "2018-07-31"),
    "east_lothian": (55.94, -2.74, "2016-07-01", "2018-07-31"),
    "kirkcaldy": (56.11, -3.16, "2016-07-01", "2018-07-31"),
    "pune": (18.52, 73.86, "2018-01-01", "2020-06-30"),
    "aurangabad": (19.88, 75.34, "2018-01-01", "2020-06-30"),
    "kanpur": (26.45, 80.33, "2018-01-01", "2020-06-30"),
    "gonda": (27.13, 81.96, "2018-01-01", "2020-06-30"),
    "colombo_north": (7.07, 79.89, "2023-08-01", "2024-12-31"),
    "colombo": (6.85, 79.90, "2023-08-01", "2024-12-31"),
    "kalutara": (6.58, 79.96, "2023-08-01", "2024-12-31"),
    "galle": (6.10, 80.15, "2023-08-01", "2024-12-31"),
    "mathura": (27.49, 77.67, "2019-04-01", "2021-10-31"),
    "bareilly": (28.37, 79.43, "2019-04-01", "2021-10-31"),
    "lahore": (31.52, 74.36, "2018-05-01", "2019-07-31"),
    # GoiEner (pvs/data/goiener.py): province capitals; homes outside the four provinces use bilbao
    "donostia": (43.32, -1.98, "2014-10-01", "2022-06-30"),
    "bilbao": (43.26, -2.93, "2014-10-01", "2022-06-30"),
    "vitoria": (42.85, -2.67, "2014-10-01", "2022-06-30"),
    "pamplona": (42.82, -1.64, "2014-10-01", "2022-06-30"),
    # CAMSL (pvs/data/camsl.py): central Tokyo
    "tokyo": (35.69, 139.69, "2017-05-01", "2019-01-01"),
    # ECD-UY (pvs/data/ecd_uy.py): department capitals
    "uy_montevideo": (-34.9, -56.19, "2018-12-01", "2020-11-10"),
    "uy_artigas": (-30.4, -56.47, "2018-12-01", "2020-11-10"),
    "uy_canelones": (-34.52, -56.28, "2018-12-01", "2020-11-10"),
    "uy_cerro_largo": (-32.37, -54.17, "2018-12-01", "2020-11-10"),
    "uy_colonia": (-34.47, -57.84, "2018-12-01", "2020-11-10"),
    "uy_durazno": (-33.38, -56.52, "2018-12-01", "2020-11-10"),
    "uy_flores": (-33.52, -56.9, "2018-12-01", "2020-11-10"),
    "uy_florida": (-34.1, -56.21, "2018-12-01", "2020-11-10"),
    "uy_lavalleja": (-34.38, -55.24, "2018-12-01", "2020-11-10"),
    "uy_maldonado": (-34.91, -54.96, "2018-12-01", "2020-11-10"),
    "uy_paysandu": (-32.32, -58.08, "2018-12-01", "2020-11-10"),
    "uy_rio_negro": (-33.13, -58.3, "2018-12-01", "2020-11-10"),
    "uy_rivera": (-30.9, -55.55, "2018-12-01", "2020-11-10"),
    "uy_rocha": (-34.48, -54.33, "2018-12-01", "2020-11-10"),
    "uy_salto": (-31.38, -57.96, "2018-12-01", "2020-11-10"),
    "uy_san_jose": (-34.34, -56.71, "2018-12-01", "2020-11-10"),
    "uy_soriano": (-33.25, -58.03, "2018-12-01", "2020-11-10"),
    "uy_tacuarembo": (-31.71, -55.98, "2018-12-01", "2020-11-10"),
    "uy_treinta_y_tres": (-33.23, -54.38, "2018-12-01", "2020-11-10"),
    # DELM South Africa (pvs/data/delm_za.py): site coordinates of delprocess site_geo.csv; 40 days before 2004 to
    # the end of 2014
    "za_bophelong": (-26.69245893, 27.79967542, "2003-11-20", "2014-12-31"),
    "za_butterworth": (-32.31762239, 28.20553465, "2003-11-20", "2014-12-31"),
    "za_dinokana": (-25.44, 25.86, "2003-11-20", "2014-12-31"),
    "za_dipelaneng": (-29.51060165, 27.14995751, "2003-11-20", "2014-12-31"),
    "za_driekoppies": (-25.7, 31.55, "2003-11-20", "2014-12-31"),
    "za_ga_luka": (-25.507355, 27.190905, "2003-11-20", "2014-12-31"),
    "za_ga_nkoane": (-24.416673, 29.783335, "2003-11-20", "2014-12-31"),
    "za_greenturf": (-33.99, 18.53, "2003-11-20", "2014-12-31"),
    "za_hankey": (-33.824081, 24.871931, "2003-11-20", "2014-12-31"),
    "za_kabega": (-33.95, 25.49, "2003-11-20", "2014-12-31"),
    "za_khayelitsha": (-34.04, 18.69, "2003-11-20", "2014-12-31"),
    "za_la_lucia": (-29.748282, 31.066504, "2003-11-20", "2014-12-31"),
    "za_matshana": (-28.75, 31.85, "2003-11-20", "2014-12-31"),
    "za_matsulu": (-25.51232515, 31.34582484, "2003-11-20", "2014-12-31"),
    "za_peacetown": (-28.44, 29.74, "2003-11-20", "2014-12-31"),
    "za_phomolong": (-28.01601881, 27.08179789, "2003-11-20", "2014-12-31"),
    "za_seloshesa": (-29.19967496, 26.80923109, "2003-11-20", "2014-12-31"),
    "za_vlaklaagte": (-25.33, 28.87, "2003-11-20", "2014-12-31"),
    "za_wattville": (-26.221098, 28.30327, "2003-11-20", "2014-12-31"),
    "za_westridge": (-34.04, 18.59, "2003-11-20", "2014-12-31"),
    "za_woodhill": (-25.81463, 28.315609, "2003-11-20", "2014-12-31"),
    # mini-grid sites (pvs/data/minigrid.py): site coordinates of minigridprojects.parquet rounded to 4 decimals;
    # 40 days before the first reading to 1 day after the last
    "kakuma_3_okapi": (3.7664, 34.8255, "2022-11-08", "2025-06-04"),
    "kalobeyei_settlement": (3.7721, 34.7322, "2019-11-22", "2025-12-17"),
    "kalobeyei_town": (3.7671, 34.6258, "2019-08-06", "2025-08-27"),
    "kangitan_kori": (2.4328, 35.4265, "2021-09-22", "2025-10-02"),
    "kapelbok": (2.0984, 35.418, "2021-08-19", "2025-10-02"),
    "katiko": (3.7954, 35.8369, "2021-08-17", "2025-08-27"),
    "locheremoit": (2.7594, 35.6478, "2021-08-20", "2024-05-02"),
    "lomekwi": (3.9156, 35.8366, "2021-08-17", "2025-08-27"),
    "lorengelup": (3.048, 35.9437, "2021-10-12", "2025-08-27"),
    "nakukulas": (2.2002, 35.8127, "2021-08-30", "2025-08-27"),
    "ndeda": (-0.2218, 34.117, "2018-05-04", "2025-08-27"),
    "ngurunit": (1.7406, 37.3139, "2020-01-23", "2025-08-28"),
    "olkiramatian": (-1.8717, 36.15, "2020-12-25", "2025-08-25"),
    "oyamo": (-0.2305, 34.1493, "2020-12-04", "2025-08-27"),
    "ringiti": (-0.4555, 33.9327, "2018-05-16", "2025-10-02"),
    "akipelai": (4.6303, 6.3392, "2020-03-07", "2025-08-27"),
    "balep": (6.1211, 8.6864, "2020-06-15", "2025-12-14"),
    "bendeghe_afi": (6.1156, 8.7281, "2021-12-29", "2025-09-26"),
    "ekong_anaku": (5.1056, 8.6639, "2022-01-07", "2024-11-06"),
    "emereoke": (4.5048, 7.6714, "2022-03-09", "2025-08-26"),
    "oloibiri": (4.6665, 6.3086, "2020-02-14", "2025-12-16"),
    "opu": (6.1179, 8.6964, "2021-12-01", "2025-08-25"),
    "ozuzu": (5.1278, 6.9968, "2020-06-15", "2025-12-16"),
}


def name_for(latitude, longitude):
    for name, (lat, lon, _, _) in LOCATIONS.items():
        if abs(lat - latitude) < 1e-6 and abs(lon - longitude) < 1e-6:
            return name
    raise KeyError(f"no weather location at {latitude}, {longitude}")


def fetch(name):
    lat, lon, start, end = LOCATIONS[name]
    params = {"latitude": lat, "longitude": lon, "start_date": start, "end_date": end, "timezone": "GMT",
              "hourly": ",".join(VARIABLES)}
    for attempt in range(5):
        response = requests.get(API, params=params, timeout=120)
        if response.status_code == 200:
            break
        time.sleep(10 * (attempt + 1))
    response.raise_for_status()
    data = response.json()
    frame = pd.DataFrame({"time_utc": pd.to_datetime(data["hourly"]["time"], utc=True),
                          **{new: data["hourly"][old] for old, new in VARIABLES.items()}})
    frame["wind_ms"] = frame["wind_ms"] / 3.6
    OUT.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(OUT / f"{name}.parquet", index=False)
    meta = {"name": name, "requested": [lat, lon], "grid_point": [data["latitude"], data["longitude"]],
            "elevation_m": data.get("elevation"), "hours": len(frame), "source": "ERA5 via Open-Meteo archive API",
            "missing": {c: int(frame[c].isna().sum()) for c in VARIABLES.values()}}
    (OUT / f"{name}.json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta


def load(name):
    return pd.read_parquet(OUT / f"{name}.parquet")


if __name__ == "__main__":
    for location in LOCATIONS:
        if not (OUT / f"{location}.parquet").exists():
            print(json.dumps(fetch(location)))
