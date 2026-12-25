"""GoiEner smart meters, Spain 2014-22 (Zenodo doi:10.5281/zenodo.7362094, record 7362094; Quesada, Astigarraga, Merveille
and Borges, "An electricity smart meter dataset of Spanish households: insights into consumption patterns", Scientific
Data 11:59, 2024, doi:10.1038/s41597-023-02846-0). The record's licence is stated twice and differently: CC BY-SA in its
text, CC BY 4.0 in its rights field.

Inputs (data/raw/goiener/): metadata.csv (one row per supply point: series length and gaps, last contract's dates, tariff
and contracted power p1-p6 in kW, self-consumption type, province, municipality and postcode (only for municipalities over
50,000 inhabitants), CNAE activity code) and raw.tzst (25,559 headerless CSVs "stamp,kWh", one per supply point; the
domestic ones are unpacked once into extracted/raw_pub/, 13 GB). The other three archives are not used:
- raw: hourly series as delivered by the distributors, duplicates resolved, not cleaned, gaps left as missing rows;
- imp-pre / imp-in / imp-post: the same readings before 2020-03-01 / 2020-03-01 to 2021-05-30 / after 2021-05-30, only
  series of a year or more, every gap filled (linear up to 8 h, longer gaps with the previous week repeated) and flagged.
The targets use raw because a target hour must be measured: an imputed hour is a copy of other days of the same home, and
the one-year rule drops the shorter series. (Checked on one series: the imp-pre values equal the raw ones except the
filled hours, flagged 1.)

Outputs (data/processed/goiener/):
- households.jsonl: every domestic supply point (CNAE divisions 97 and 98); members, dwelling and devices not recorded;
- hourly.parquet: home (categorical), date, hour, kwh, only hours inside the recorded contract and the evaluation window;
- dropped_codes.csv: supply points not kept, per CNAE code; summary.json.

Units and time (checked on the data):
- unit: kWh per hour (paper, Table 4 and "Data Records"); resolution 1 Wh; medians of 4.2 kWh/day fit contracted powers of
  3.45 kW, so the values are neither Wh nor kW over another interval;
- clock: local Spanish civil time. 02:00 is absent on every spring clock-change day and absent or averaged on every autumn
  one; the paper says the series keep local time (and "no DST" only in the filled imp-* files);
- a stamp is the END of its hour: series run from 01:00 to 00:00 of the next day, and 64 street-lighting supply points
  (CNAE 8411, Gipuzkoa and Bizkaia) switch on within stamp 18:00 in December (40% of the hour, i.e. 17:36, sunset 17:33-17:37)
  and within stamp 22:00 in June (26%, i.e. 21:44, sunset 21:49-21:53), and off within stamp 07:00 in June (45%, i.e. 06:27,
  sunrise 06:26-06:30). Read as hour starts, every switch would come an hour after sunset or sunrise, in both seasons. So clock
  hour = stamp - 1 h, on both sides of the clock change. Clock-change days are dropped (an hour is missing or averaged).

Decisions (ASSUMPTIONS are marked):
- Contract window. metadata describes only the LAST contract (paper, "Usage Notes"), so a tariff and a power are recorded
  only from contract_start_date to contract_end_date (or the last reading). An hour is kept only inside that range, so the
  tariff in meta.tariffs and the facts holds for every target day.
- Evaluation window (ASSUMPTION). 2.0TD, 3.0TD and 6.xTD homes: from 2021-06-01, the day these tariffs began and after the
  restrictions of 2020-21. Homes with a pre-2021 tariff (2.0A, 2.0DHA, 2.0DHS, 2.1x, 3.x): before 2020-03-01, the paper's own
  boundary for the pandemic. Readings between 2020-03-01 and 2021-05-31 are lockdown and curfew life and are not written,
  and neither are 2.0TD homes' readings before 2021-06-01, because their earlier tariff is not recorded (14,745 homes
  have a contract row starting on 2021-06-01, when the tariff changed by law). One home therefore has one tariff.
- One series (a 6.1TD supply) is quarter-hourly with its :00 rows mixed in; none of its rows is an hour, so all are dropped.
- Missing hours are absent rows and stay absent; no hour is filled. NaN and negative values are dropped. Values above
  15 kWh in an hour are dropped for low-power (2.x) homes: 15 kW is the legal limit of those tariffs, and 2.0TD homes
  contract 3.45 kW (median); the cap removes meter errors and multiplied readings, not peaks. 3.x and 6.x homes are
  excluded from evaluation anyway and keep their values.
- A run of 24 or more consecutive hours with the same non-zero value is dropped as a distributor's estimate, not a
  measurement (ASSUMPTION; the paper does not flag estimated readings, data collection methods 4-6).
- Domestic (ASSUMPTION): CNAE divisions 97 (households as employers of domestic staff) and 98 (activities of households
  for their own use), which is how dwellings are coded; the paper says codes starting with 98 "indicate households".
- Region: by province, with the postcode prefix where the province is missing; 20 Gipuzkoa, 48 Bizkaia, 01 Araba/Alava,
  31 Navarra, otherwise "other" (the rest of Spain). Where both exist they
  agree except for two points (the province is kept); no domestic point lacks a province.
- device_region "UK" (ASSUMPTION): the closest European appliance stock in the device library; nothing Spanish is stored.
- The home's coordinates are the weather location of its region (province capital); "other" homes use Bilbao weather
  (ASSUMPTION, wrong for Madrid, Huelva or Valencia homes, but they are a small share and their towns are mostly unknown).
- meta.exclude names homes the evaluation leaves out, with the reason:
  "self-consumption": self_consumption_type 41, 42, 43 or 2B (the meter's incoming register is net of solar);
  "not a household tariff": last tariff outside 2.x (3.x and 6.x are for supplies over 15 kW);
  "negative readings": any negative hour (3 homes): the register nets generation that the metadata may not declare;
  "mostly empty": median measured day under 0.5 kWh, a third of the mean fridge of the Atlantic zone (552 kWh a year,
  SPAHOUSEC; the threshold is an ASSUMPTION): garages, stairwells, stores, empty homes; computed on complete days of the
  evaluation window;
  "readings beyond its connection": more than 0.1% of readings over 15 kWh in an hour for a 2.x home;
  "no complete day in the evaluation window".
  No exclusion reads the shape of the load, and second homes used in summer only stay in.

    python -m pvs.data.goiener
"""
import json
import subprocess
from concurrent.futures import ProcessPoolExecutor
from datetime import date

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from pvs import paths
from pvs.data import weather as WX
from pvs.data.schema import Household, write_households

RAW = paths.RAW / "goiener"
SERIES = RAW / "extracted" / "raw_pub"
OUT = paths.PROCESSED / "goiener"
WORKERS = 24
DOMESTIC = ("97", "98")                                # CNAE divisions of households
PROVINCE_REGION = {"Gipuzkoa": "Gipuzkoa", "Bizkaia": "Bizkaia", "Araba/Alava": "Araba/Alava", "Navarra": "Navarra"}
POSTCODE_REGION = {"20": "Gipuzkoa", "48": "Bizkaia", "01": "Araba/Alava", "31": "Navarra"}
WEATHER = {"Gipuzkoa": "donostia", "Bizkaia": "bilbao", "Araba/Alava": "vitoria", "Navarra": "pamplona", "other": "bilbao"}
NEW_TARIFFS = date(2021, 6, 1)                          # 2.0TD, 3.0TD, 6.xTD replaced the older tariffs on this day
COVID_START = date(2020, 3, 1)                          # the paper's boundary between imp-pre and imp-in
HOUSEHOLD_TARIFFS = {"2.0TD", "2.0A", "2.0DHA", "2.0DHS", "2.1A", "2.1DHA", "2.1DHS"}
CAP_KWH = 15.0                                          # an hour of a 2.x home above this is not a measurement
FLAT_HOURS = 24
EMPTY_KWH_DAY, OVER_CAP_SHARE = 0.5, 0.001
SELF_CONSUMPTION = {"41", "42", "43", "2B"}
POWER = ("p1", "p2", "p3", "p4", "p5", "p6")
TARIFF_TEXT = {
    "2.0TD": "contracted tariff 2.0TD: three-period time-of-use (peak Mon-Fri 10-14 and 18-22 h; mid Mon-Fri 8-10, 14-18 "
             "and 22-24 h; cheap 0-8 h and all weekend and national holidays)",
    "2.0A": "contracted tariff 2.0A: one price all day",
    "2.0DHA": "contracted tariff 2.0DHA: two-period time-of-use (cheap 22-12 h in winter and 23-13 h in summer)",
    "2.0DHS": "contracted tariff 2.0DHS: three-period time-of-use with a super-cheap night period (01-07 h)"}
CNAE_NAMES = {"8411": "public administration", "5210": "storage (car parks, warehouses)", "5630": "bars", "5610": "restaurants",
              "8559": "other education", "4110": "building promotion", "7490": "professional services",
              "8520": "primary education", "4719": "other retail", "9311": "sports facilities", "9499": "associations",
              "3600": "water supply", "9329": "recreation", "6820": "letting of property", "9602": "hairdressers"}


def metadata():
    table = pd.read_csv(RAW / "metadata.csv", dtype=str)
    table["cnae"] = table["cnae"].fillna("missing")
    return table


def unpack(users):
    """Unpack the domestic series once; a complete unpack has one CSV per user."""
    missing = [u for u in users if not (SERIES / f"{u}.csv").exists()]
    if not missing:
        return
    SERIES.parent.mkdir(parents=True, exist_ok=True)
    listing = RAW / "extracted" / "members.txt"
    listing.write_text("".join(f"raw_pub/{u}.csv\n" for u in missing))
    subprocess.run(["tar", "--zstd", "-xf", str(RAW / "raw.tzst"), "-C", str(RAW / "extracted"), "--no-same-owner",
                    "--no-same-permissions", "-T", str(listing)], check=True)
    listing.unlink()


def region_of(province, postcode):
    if province in PROVINCE_REGION:
        return PROVINCE_REGION[province]
    if isinstance(province, str) and province:
        return "other"
    prefix = str(postcode).zfill(5)[:2] if isinstance(postcode, str) and postcode else ""
    return POSTCODE_REGION.get(prefix, "other")


def evaluation_window(tariff):
    return (NEW_TARIFFS, None) if tariff and tariff.endswith("TD") else (None, COVID_START)


def home_window(row):
    """First and last date (inclusive) of the home's recorded contract inside the evaluation window, or None."""
    tariff = row["contracted_tariff"] if isinstance(row["contracted_tariff"], str) else None
    start, end = evaluation_window(tariff)
    c0 = date.fromisoformat(row["contract_start_date"]) if isinstance(row["contract_start_date"], str) else None
    c1 = date.fromisoformat(row["contract_end_date"]) if isinstance(row["contract_end_date"], str) else None
    first = max([d for d in (c0, start) if d], default=None)
    ends = [d for d in (c1, (date.fromordinal(end.toordinal() - 1) if end else None)) if d]
    last = min(ends) if ends else None
    return (first, last) if first is None or last is None or first <= last else None


def read_series(user):
    table = pacsv.read_csv(SERIES / f"{user}.csv", read_options=pacsv.ReadOptions(column_names=["stamp", "kwh"], use_threads=False),
                           convert_options=pacsv.ConvertOptions(column_types={"stamp": pa.timestamp("s"), "kwh": pa.float64()}))
    return table.to_pandas()


def flat_runs(values):
    """Rows inside a run of FLAT_HOURS or more identical non-zero values."""
    change = np.r_[True, values[1:] != values[:-1]]
    run = np.cumsum(change) - 1
    length = np.bincount(run)[run]
    return (length >= FLAT_HOURS) & (values != 0)


def clean(args):
    """One home: kept hours as arrays plus the counts for the report and the exclusion checks."""
    user, low_power, first, last = args
    df = read_series(user)
    info = {"user": user, "rows": len(df), "nan": int(df["kwh"].isna().sum()), "negative": int((df["kwh"] < 0).sum()),
            "off_hour": int(((df["stamp"].dt.minute != 0) | (df["stamp"].dt.second != 0)).sum()),
            "duplicates": int(df["stamp"].duplicated().sum())}
    df = df[df["kwh"].notna() & (df["kwh"] >= 0)]
    if info["off_hour"]:                                                    # quarter-hour series: its :00 rows are not hours
        df = df.iloc[:0]
    df = df[~df["stamp"].duplicated(keep=False)].sort_values("stamp")
    info["first_reading"], info["last_reading"] = (str(df["stamp"].iloc[0]), str(df["stamp"].iloc[-1])) if len(df) else (None, None)
    local = df["stamp"] - pd.Timedelta("1h")                                # hour start, local clock
    inside = np.ones(len(df), bool)
    if first:
        inside &= (local >= pd.Timestamp(first)).to_numpy()
    if last:
        inside &= (local < pd.Timestamp(last) + pd.Timedelta("1D")).to_numpy()
    days = local.dt.normalize()
    unique = pd.DatetimeIndex(days.unique())
    shift = {d for d in unique if _is_clock_change(d)}
    inside &= ~days.isin(shift).to_numpy()
    over = (df["kwh"] > CAP_KWH).to_numpy() & low_power
    flat = flat_runs(df["kwh"].to_numpy())
    info.update(rows_in_window=int(inside.sum()), over_cap=int((over & inside).sum()), flat=int((flat & inside & ~over).sum()))
    keep = inside & ~over & ~flat
    hour, kwh = local[keep], df["kwh"].to_numpy(np.float32)[keep]
    date_, h = hour.dt.normalize(), hour.dt.hour.to_numpy(np.int8)
    total = pd.Series(kwh).groupby(date_.to_numpy()).agg(["size", "sum"])
    complete = total[total["size"] == 24]["sum"]
    info["complete_days"] = int(len(complete))
    info["kwh_day_median"] = float(complete.median()) if len(complete) else None
    info["kwh_day_mean"] = float(complete.mean()) if len(complete) else None
    info["zero_day_share"] = float((complete == 0).mean()) if len(complete) else None
    info["kept"] = int(keep.sum())
    table = pa.table({"date": pa.array(date_.to_numpy().astype("datetime64[D]"), pa.date32()), "hour": pa.array(h), "kwh": pa.array(kwh)})
    return info, table


def _is_clock_change(day):
    """Last Sunday of March or October (the day Spain changes clocks, 1:00 UTC)."""
    return day.day_of_week == 6 and day.month in (3, 10) and (day + pd.Timedelta("7D")).month != day.month


def contract_power(row):
    values = {p: float(row[p]) for p in POWER if isinstance(row[p], str) and float(row[p]) > 0}
    return values


def household(row, info):
    tariff = row["contracted_tariff"] if isinstance(row["contracted_tariff"], str) else None
    province = row["province"] if isinstance(row["province"], str) else None
    municipality = row["municipality"] if isinstance(row["municipality"], str) else None
    region = region_of(row["province"], row["zip_code"])
    location = WEATHER[region]
    lat, lon = WX.LOCATIONS[location][:2]
    power = contract_power(row)
    start = row["contract_start_date"] if isinstance(row["contract_start_date"], str) else None
    end = row["contract_end_date"] if isinstance(row["contract_end_date"], str) else None
    facts = [f"place: {municipality + ', ' if municipality else ''}{province or 'province not recorded'}, Spain"
             + ("" if province is None or region != "other" else " (outside the Basque Country and Navarre)")]
    if tariff:
        facts.append(TARIFF_TEXT.get(tariff, f"contracted tariff {tariff} (a tariff for supplies of 10-15 kW or more)")
                     + f", in force from {start or 'an unknown date'}" + (f" to {end}" if end else ""))
    if power:
        values = sorted(set(power.values()))
        facts.append("contracted power (a limit of the connection, not consumption): "
                     + (f"{values[0]:g} kW in every period" if len(values) == 1 else
                        ", ".join(f"{p.upper()} {v:g} kW" for p, v in power.items())))
    facts.append("household members, dwelling and appliances are not recorded")
    exclude = []
    self_type = row["self_consumption_type"] if isinstance(row["self_consumption_type"], str) else None
    if self_type in SELF_CONSUMPTION:
        exclude.append("self-consumption: the meter's incoming register is net of solar generation")
    if info.get("negative"):
        exclude.append("negative readings: the register nets generation")
    if tariff not in HOUSEHOLD_TARIFFS:
        exclude.append(f"not a household tariff: {tariff or 'not recorded'}")
    if info.get("complete_days", 0) == 0:
        exclude.append("no complete day in the evaluation window")
    elif info["kwh_day_median"] < EMPTY_KWH_DAY:
        exclude.append("mostly empty: median day under 0.5 kWh (not a lived-in home)")
    if info.get("rows_in_window") and info["over_cap"] / info["rows_in_window"] > OVER_CAP_SHARE:
        exclude.append("readings beyond its connection: more than 0.1% of hours above 15 kWh")
    return Household(
        id=f"goiener:{row['user']}", dataset="goiener", source_id=row["user"], country="Spain", region=region,
        timezone="Europe/Madrid", latitude=lat, longitude=lon, device_region="UK", n_people=None, members=[], devices={},
        facts=facts,
        meta={"province": province, "municipality": municipality, "postcode": row["zip_code"] if isinstance(row["zip_code"], str) else None,
              "cnae": row["cnae"], "weather": location,
              "tariffs": [{"from": start, "to": end, "tariff": tariff, "power_kw": power}] if tariff else [],
              "self_consumption_type": self_type, "first_reading": info.get("first_reading"), "last_reading": info.get("last_reading"),
              "checks": {k: info.get(k) for k in ("complete_days", "kwh_day_median", "zero_day_share", "over_cap", "flat")},
              "exclude": exclude})


def main():
    meta = metadata()
    domestic = meta["cnae"].str[:2].isin(DOMESTIC) & meta["cnae"].str.isdigit()
    dropped = meta[~domestic].groupby("cnae").size().sort_values(ascending=False)
    OUT.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"cnae": dropped.index, "supply_points": dropped.to_numpy(),
                  "activity": [CNAE_NAMES.get(c, "") for c in dropped.index]}).to_csv(OUT / "dropped_codes.csv", index=False)
    homes = meta[domestic].sort_values("user").reset_index(drop=True)
    print(json.dumps({"supply_points": len(meta), "domestic": len(homes), "dropped": int((~domestic).sum())}), flush=True)
    unpack(homes["user"].tolist())
    jobs, windows = [], []
    for _, row in homes.iterrows():
        window = home_window(row)
        low = row["contracted_tariff"] in HOUSEHOLD_TARIFFS
        windows.append(window)
        if window:
            jobs.append((row["user"], low, window[0], window[1]))
    infos, batch, schema = {}, [], pa.schema([("home", pa.dictionary(pa.int32(), pa.string())), ("date", pa.date32()),
                                   ("hour", pa.int8()), ("kwh", pa.float32())])
    path = OUT / "hourly.parquet"
    writer = pq.ParquetWriter(path, schema, compression="zstd")

    def flush():                                         # one row group per batch, with only that batch's home names
        if not batch:
            return
        names = pa.array([f"goiener:{u}" for u, _ in batch])
        codes = pa.array(np.repeat(np.arange(len(batch), dtype=np.int32), [len(t) for _, t in batch]))
        rows = pa.concat_tables([t for _, t in batch]).combine_chunks()
        home = pa.DictionaryArray.from_arrays(codes, names)
        writer.write_table(pa.table([home, rows["date"], rows["hour"], rows["kwh"]], schema=schema), row_group_size=10**9)
        batch.clear()

    try:
        with ProcessPoolExecutor(WORKERS) as pool:
            for n, (info, table) in enumerate(pool.map(clean, jobs, chunksize=8)):
                infos[info["user"]] = info
                if len(table):
                    batch.append((info["user"], table))
                if len(batch) >= 500:
                    flush()
                if n % 4000 == 0:
                    print(json.dumps({"homes_done": n + 1}), flush=True)
            flush()
    finally:
        writer.close()
    hh = [household(row, infos.get(row["user"], {})) for _, row in homes.iterrows()]
    write_households(hh, OUT / "households.jsonl")
    kept = [h for h in hh if not h.meta["exclude"]]
    med = np.array([h.meta["checks"]["kwh_day_median"] for h in kept])
    means = np.array([infos[h.source_id]["kwh_day_mean"] for h in kept])
    reasons = {}
    for h in hh:
        for r in h.meta["exclude"]:
            reasons[r.split(":")[0]] = reasons.get(r.split(":")[0], 0) + 1
    out = pq.ParquetFile(path)
    stats = [out.metadata.row_group(i).column(1).statistics for i in range(out.metadata.num_row_groups)
             if out.metadata.row_group(i).num_rows]
    summary = {
        "supply_points": len(meta), "domestic": len(homes), "excluded": len(hh) - len(kept), "kept": len(kept),
        "exclude_reasons": reasons, "by_region": pd.Series([h.region for h in hh]).value_counts().to_dict(),
        "kept_by_region": pd.Series([h.region for h in kept]).value_counts().to_dict(),
        "hours": out.metadata.num_rows, "hourly_parquet_mb": round(path.stat().st_size / 1e6, 1),
        "first_date": str(min(s.min for s in stats)), "last_date": str(max(s.max for s in stats)),
        "kept_homes_kwh_day": {"mean": round(float(means.mean()), 2), "median_of_medians": round(float(np.median(med)), 2)},
        "contracts": homes["contracted_tariff"].fillna("missing").value_counts().to_dict(),
        "kept_by_tariff": pd.Series([h.meta["tariffs"][0]["tariff"] for h in kept]).value_counts().to_dict(),
        "dropped": {k: int(sum(i[k] for i in infos.values())) for k in ("nan", "negative", "off_hour", "duplicates", "over_cap", "flat")},
        "rows_in_window": int(sum(i["rows_in_window"] for i in infos.values()))}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
