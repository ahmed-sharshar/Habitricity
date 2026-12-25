"""Community solar mini-grids in Kenya and Nigeria (Renewvia Energy), 2018-2025: "High-Frequency, Multi-Domain Operational
Dataset for Community Solar Mini-Grids in Kenya and Nigeria" (Zenodo doi:10.5281/zenodo.22149102, CC BY-SA 4.0; data
dictionary and cleaning code: github.com/Renewvia-Energy/minigrid-dataset).

Inputs (data/raw/minigrid/):
- customers.parquet: one row per connection (11,942): customerAccountNumber (pseudonymised; the key of the readings and
  payments), projectName (site), meteringBaseStation, customerType (Residential, Shop, Church, School, ...), meterRole,
  tariff (plan name), createdTime, gender (account holder), householdSizeMales / Females / Others, isPostpaid;
- minigridprojects.parquet: one row per site (24): country, lat / long, PV, battery and diesel sizes, power-on date;
- meteringbasestations.parquet: base station -> site, timezoneOffsetUtc (Kenya 3, Nigeria 1);
- meteringplatformtariffs.parquet: current rate (local currency per kWh) of each tariff name at each base station;
- paymentvalidations.parquet, paymentconfirmations.parquet: mobile-money top-ups (customerAccountNumber, time, amount);
- sparkmeterreadings_clean_<base station>.parquet (27 files, 22 sites): the dataset's derived 15-minute product,
  meter_customer_code (= customerAccountNumber), meter_type, slot_start, energy_kwh, imputation_method
  (observed | profile | uniform), tariff (the customer's most common tariff name).
Not used: sparkmetercustomers.parquet (a platform snapshot whose ids are hashed differently and do not link to the
readings), sparkmetertransactions.parquet and tariffs.parquet (history of the same payments and rates), vrmgeneration
.parquet (site telemetry; used only for the time check below). The steamaco and Okra base stations (most of Kalobeyei
Settlement's later villages, Emakalakala) have no readings in the dataset.

Outputs (data/processed/minigrid_ke/ and data/processed/minigrid_ng/):
- households.jsonl: residential connections with readings (rules below);
- hourly.parquet: home, date, hour (local clock), kwh, n_observed (quarter-hours of the hour flagged "observed");
- credit_runout.parquet: home, date, runout_slots, other_missing_slots: 15-minute slots of the local day with no row in
  the readings, split into credit run-outs (gap ended by a top-up) and other gaps, for study; they are not in hourly;
- summary.json: counts and the checks below.

Checks made on the source:
- Units: energy_kwh is the energy of the 15-minute slot in kWh (data dictionary; values on a 0.001 kWh grid, the meter's
  1 Wh register step). Residential use is tiny: in Turkana villages the mean observed slot is 0.3-1.5 Wh (about 40 Wh a
  day, lights and phone charging), in Kalobeyei 1-6 Wh, in Nigerian sites 3-20 Wh; the largest hour is 5.5 kWh.
- Time: slot_start is UTC (data dictionary; computed from the meters' UTC heartbeats). Checked three ways: (1) the end of
  a gap without readings coincides with a top-up payment of the same customer (the relay reconnects): in Kenya the gap
  ends 3 hours before the M-PESA time stamp (East Africa Time, UTC+3) at the same quarter-hour in most cases, in
  Nigeria at the paymentvalidations stamp (UTC) and 1 hour before the paymentconfirmations stamp (UTC+1); (2) the
  residential mean peaks at 16:00-17:00 UTC in Kenya = 19:00-20:00 local, after sunset (about 18:45 local), and at
  19:00 UTC = 20:00 local in Nigeria; read as local time, Kenyan lighting would peak before sunset; (3) the hourly site
  total of the readings, shifted by 0..+-5 h, against the inverters' AC consumption (vrmgeneration, site local time,
  Aug 2023 - Dec 2024): the best shift is +3 h at 7 of 9 Kenyan sites (+1 h at Locheremoit, Nakukulas) and +1 h at 4
  of 6 Nigerian sites (0 at Balep, Emereoke). Local time = UTC + the base station's timezoneOffsetUtc (Kenya and
  Nigeria keep no daylight saving). summary.json "stations" keeps each base station's mean profile and lag histogram.
- Observed share: 6-96% of rows (by base station; Kenya 46%, Nigeria 28%) are "observed" (a single 15-minute register difference); the rest
  spread a multi-slot register difference over the slots of a communication gap by the customer's own mean daily
  profile ("profile") or evenly ("uniform"). Gaps are long (median about 10 hours at the Nigerian sites).
- Credit run-outs: when prepaid credit runs out the meter's state is not "on" and the cleaning code drops those
  transitions, so the readings have no rows (not zeros). 21-93% of gaps without rows (by base station) end in the
  quarter-hour of a top-up by the same customer. Long runs of zero readings are not related to top-ups (night hours
  without use, 1 Wh steps).
- Grid or system outages: with at least 10 meters reporting, slots with 95% of a site's meters at zero occur only in
  Turkana villages (1-13% of slots, 22:00-05:00 local, observed rows): villages with lights only and no night load, or
  a night switch-off; elsewhere none. A meter without supply sends no heartbeat, so an outage becomes part of a
  communication gap (reconstructed rows or no rows), not a visible zero, and its hours are not complete.
- Duplicates: a few customers have two series for the same slots (two meters or two platforms on one account): Ozuzu
  2.5 M rows, Balep 0.66 M, Akipelai and Oloibiri about 10 k; every slot that appears twice is dropped.

Rules:
- Households: customerType "Residential" with meterRole "Customer Meter" and readings in the clean product. Every other
  customer type (shops, churches, schools, bars, clinics, NGO and government offices, telecom towers, water projects,
  ...) is left out and counted in summary.json. A residential connection on a non-residential tariff (Commercial,
  Religious Institution, Free) or whose readings carry such a tariff, or whose readings are flagged meter_type other than
  "customer", is kept with meta.exclude (the evaluation leaves it out).
- Household size: the sign-up form's householdSizeOthers holds the total where only it is filled, and equals males +
  females in rows where all three are filled and it is non-zero; so n_people = males + females when both are recorded
  (and "others" is blank, 0 or equal to their sum), = "others" when only it is recorded, else unknown; 0 and more than 20
  people are taken as entry errors (unknown). Members P1..Pn, adult or child unknown. ASSUMPTION on the field meaning.
- Hourly kWh per local clock hour, kept only when it is a direct register measurement: all four quarter-hours have a
  row and a reading exists at both full hours (the slot before or the first slot of the hour is observed, and the last
  slot of the hour or the slot after it is observed). The hour's energy is then the register difference across it,
  whatever the split inside the hour. Rows flagged observed only (n_observed == 4) give 18% (Kenya) and 24% (Nigeria)
  fewer complete days, 12% and 19% fewer tasks, and no task at the largest base station (Kalobeyei Village 1A), so the
  register rule is used; n_observed keeps the strict rule available. Hours outside 0-15 kWh are dropped (none found).
- Credit run-outs: a gap without rows is a credit run-out when the same customer's top-up falls between 30 minutes
  before and 15 minutes after the first slot that has a row again (payment times converted to UTC: Kenya both tables
  UTC+3, Nigeria validations UTC and confirmations UTC+1). Such slots stay out of hourly.parquet (the hour around the
  cut-off has an unknown part-slot energy, and the evaluation keeps only complete days, so its targets describe days
  with supply); their per-day counts are in credit_runout.parquet. Days of zero import are dropped by the evaluation.
- device_region "MG": the library's low-power mini-grid stock (small AC LED bulbs, small TVs, radios, efficient fans
  and fridges; pvs/devices/extra_devices.csv), other devices read as in India.
- Unrecorded members, devices and light points: pvs/data/assumed.py holds a typical home per site (TYPICAL
  ["minigrid_ke"|"minigrid_ng"]["by_region"], decisions and ASSUMPTIONs in its docstring); recorded sizes are kept.

    python -m pvs.data.minigrid
"""
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from pvs import paths
from pvs.paths import PROCESSED
from pvs.data.schema import Household, Member, write_households

RAW = paths.RAW / "minigrid"
COUNTRIES = {"Kenya": ("minigrid_ke", "Africa/Nairobi"), "Nigeria": ("minigrid_ng", "Africa/Lagos")}
# site -> (state or county, kind of place). Source: Renewvia's site list (renewvia.com/minigridsites);
# Ozuzu: Rivers State (Obokwu Ozuzu; the site list says "Cross River/Rivers", the coordinates are in Rivers State);
# Kakuma 3 - Okapi: ASSUMPTION from the name and coordinates (section 3 of Kakuma refugee camp, Turkana County).
SITES = {
    "Akipelai": ("Bayelsa State", "off-grid town in the Niger Delta"),
    "Oloibiri": ("Bayelsa State", "off-grid community in the Niger Delta"),
    "Ozuzu": ("Rivers State", "off-grid farming community"),
    "Opu": ("Cross River State", "off-grid rural community"),
    "Balep": ("Cross River State", "off-grid farming community"),
    "Ekong Anaku": ("Cross River State", "off-grid rural community"),
    "Bendeghe-Afi": ("Cross River State", "off-grid rural settlement"),
    "Emereoke": ("Akwa Ibom State", "off-grid village"),
    "Emakalakala": ("Bayelsa State", "off-grid community"),
    "Kalobeyei Settlement": ("Turkana County", "refugee settlement"),
    "Kakuma 3 - Okapi": ("Turkana County", "section of Kakuma refugee camp"),
    "Kalobeyei Town": ("Turkana County", "off-grid town"),
    "Kangitan Kori": ("Turkana County", "off-grid village"),
    "Kapelbok": ("Turkana County", "off-grid village"),
    "Katiko": ("Turkana County", "off-grid village"),
    "Locheremoit": ("Turkana County", "off-grid village"),
    "Lomekwi": ("Turkana County", "off-grid village"),
    "Lorengelup": ("Turkana County", "off-grid village"),
    "Nakukulas": ("Turkana County", "off-grid village"),
    "Ndeda": ("Siaya County", "off-grid island village in Lake Victoria"),
    "Oyamo": ("Homa Bay County", "off-grid island village in Lake Victoria"),
    "Ringiti": ("Homa Bay County", "off-grid island village in Lake Victoria"),
    "Ngurunit": ("Marsabit County", "remote off-grid village"),
    "Olkiramatian": ("Kajiado County", "off-grid Maasai village"),
}
# household plans: any name with "residential" ("Residential - Kakuma", "Oloibiri Residential", "Residential with SM16R",
# ...), the residential tiers "Tariff A".."Tariff E" of the Turkana sites, and "Unknown" (no tariff name in the readings)
RESIDENTIAL_TIERS = {"tariff a", "tariff b", "tariff c", "tariff d", "tariff e", "unknown"}
MAX_SIZE = 20                     # household sizes above this are taken as entry errors (ASSUMPTION)
PAY_WINDOW = (-30, 15)            # minutes: a top-up between 30 min before and 15 min after the first slot back
# minutes to add to payment stamps to get UTC (established from the gap ends; module docstring)
PAY_SHIFT = {("Kenya", "paymentvalidations"): -180, ("Kenya", "paymentconfirmations"): -180,
             ("Nigeria", "paymentvalidations"): 0, ("Nigeria", "paymentconfirmations"): -60}
EPOCH = pd.Timestamp("1970-01-01")


def residential_tariff(name):
    name = str(name).strip().lower()
    return "residential" in name or name in RESIDENTIAL_TIERS


def slug(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def reading_files(only=None):
    files = [f for f in sorted(RAW.glob("sparkmeterreadings_clean_*.parquet")) if only is None or station_of(f) in only]
    unfinished = [f.name for f in files if not Path(f"{f}.ok").exists()]
    if unfinished:
        raise SystemExit(f"downloads not finished: {unfinished}")
    return files


def station_of(path):
    return path.stem.removeprefix("sparkmeterreadings_clean_").replace("_", " ")


def household_size(r):
    """(n_people, (males, females) or None) from the sign-up counts, or (None, None) when they do not give a total."""
    m, f, o = (r[f"householdSize{k}"] for k in ("Males", "Females", "Others"))
    if pd.notna(m) and pd.notna(f):
        if pd.notna(o) and o > 0 and o != m + f:
            return None, None
        n, split = m + f, (int(m), int(f))
    elif pd.notna(o) and pd.isna(m) and pd.isna(f):
        n, split = o, None
    else:
        return None, None
    return (int(n), split) if 0 < n <= MAX_SIZE else (None, None)


def read_site(path, codes):
    """Rows of the wanted accounts: account index into `codes`, UTC minute of the slot start, kWh, observed, uniform,
    and each account's meter types and tariff names in the readings. Text columns are read as dictionaries, so memory
    stays near 25 bytes a row."""
    table = pq.read_table(path, columns=["meter_customer_code", "meter_type", "slot_start", "energy_kwh",
                                         "imputation_method", "tariff"],
                          read_dictionary=["meter_customer_code", "meter_type", "imputation_method", "tariff"])
    wanted = pa.array(codes, type=pa.string())
    parts = {k: [] for k in ("account", "minute", "energy", "observed", "uniform")}
    labels = []
    for i in range(table["slot_start"].num_chunks):
        code, method = table["meter_customer_code"].chunk(i), table["imputation_method"].chunk(i)
        index = pc.index_in(code.dictionary, value_set=wanted).to_numpy(zero_copy_only=False)
        index = np.where(np.isnan(index.astype(float)), -1, index).astype(np.int32)
        account = index[code.indices.to_numpy(zero_copy_only=False)]
        keep = account >= 0
        names = method.dictionary.to_pylist()
        kind = method.indices.to_numpy(zero_copy_only=False)[keep]
        parts["account"].append(account[keep])
        parts["minute"].append(table["slot_start"].chunk(i).cast("int64").to_numpy()[keep] // (60 * 10**9))
        parts["energy"].append(table["energy_kwh"].chunk(i).to_numpy(zero_copy_only=False)[keep])
        parts["observed"].append(np.isin(kind, [j for j, n in enumerate(names) if n == "observed"]))
        parts["uniform"].append(np.isin(kind, [j for j, n in enumerate(names) if n == "uniform"]))
        mtype, tariff = table["meter_type"].chunk(i), table["tariff"].chunk(i)
        combo = pd.DataFrame({"account": account[keep], "meter_type": mtype.indices.to_numpy(zero_copy_only=False)[keep],
                              "tariff": tariff.indices.to_numpy(zero_copy_only=False)[keep]}).drop_duplicates()
        combo["meter_type"] = np.asarray(mtype.dictionary.to_pylist(), dtype=object)[combo["meter_type"].to_numpy()]
        combo["tariff"] = np.asarray(tariff.dictionary.to_pylist(), dtype=object)[combo["tariff"].to_numpy()]
        labels.append(combo)
    del table
    out = [np.concatenate(parts[k]) if parts[k] else np.array([]) for k in ("account", "minute", "energy", "observed", "uniform")]
    labels = pd.concat(labels, ignore_index=True).drop_duplicates() if labels else pd.DataFrame(columns=["account", "meter_type", "tariff"])
    return (*out, labels)


def site_hours(account, minute, energy, observed, offset_h):
    """Local clock hours that are direct register measurements; also the sorted (account, quarter) arrays and counts."""
    q = (minute + 60 * offset_h) // 15                    # local quarter-hour index since 1970-01-01 00:00 local
    order = np.lexsort((q, account))
    account, q, energy, observed = account[order], q[order], energy[order], observed[order]
    dup = np.r_[False, (account[1:] == account[:-1]) & (q[1:] == q[:-1])]
    dup |= np.r_[dup[1:], False]                          # every copy of a slot that appears twice
    n_dup = int(dup.sum())
    account, q, energy, observed = account[~dup], q[~dup], energy[~dup], observed[~dup]
    nxt = np.r_[(account[1:] == account[:-1]) & (q[1:] == q[:-1] + 1), False]   # the next row is the next slot
    prv = np.r_[False, nxt[:-1]]
    read_at_start = observed | (prv & np.r_[False, observed[:-1]])               # a register reading at the slot start
    read_at_end = observed | (nxt & np.r_[observed[1:], False])                  # ... and at its end
    hour = q // 4
    start = np.flatnonzero(np.r_[True, (account[1:] != account[:-1]) | (hour[1:] != hour[:-1])])
    end = np.r_[start[1:], len(q)] - 1
    n = end - start + 1
    kwh = np.add.reduceat(energy, start)
    n_obs = np.add.reduceat(observed.astype(np.int16), start)
    anchored = (n == 4) & read_at_start[start] & read_at_end[end]               # n == 4: slots 0..3 of the hour
    sane = (kwh >= 0) & (kwh <= 15)
    keep = anchored & sane
    h = hour[start][keep]
    frame = pd.DataFrame({"account": account[start][keep], "day": h // 24, "hour": (h % 24).astype(np.int8),
                          "kwh": kwh[keep].astype(np.float32), "n_observed": n_obs[keep].astype(np.int8)})
    counts = {"rows": int(len(order)), "duplicated_rows_dropped": n_dup, "observed_rows": int(observed.sum()),
              "hours_with_rows": int(len(start)), "hours_with_four_rows": int((n == 4).sum()),
              "hours_kept": int(keep.sum()), "hours_kept_all_four_observed": int((n_obs[keep] == 4).sum()),
              "hours_dropped_outside_0_15_kwh": int((anchored & ~sane).sum())}
    return frame, account, q, counts


def gaps(account, q):
    """Runs of slots without a row inside each account's record: (account, first missing q, last missing q)."""
    i = np.flatnonzero((account[1:] == account[:-1]) & (q[1:] - q[:-1] > 1))
    return account[i + 1], q[i] + 1, q[i + 1] - 1


def payments(country, codes):
    """Top-ups of the wanted accounts from both payment tables: account index, UTC minute, amount."""
    index_of = {c: i for i, c in enumerate(codes)}
    parts = []
    for name in ("paymentvalidations", "paymentconfirmations"):
        p = pd.read_parquet(RAW / f"{name}.parquet", columns=["customerAccountNumber", "transactionDatetime", "amount",
                                                               "isTest", "paymentProcessor"])
        p = p[p["customerAccountNumber"].isin(index_of) & p["transactionDatetime"].notna()
              & (p["transactionDatetime"].dt.year > 2000) & (p["isTest"].fillna(0) != 1)]
        parts.append(pd.DataFrame({
            "account": p["customerAccountNumber"].map(index_of).to_numpy(),
            "minute": p["transactionDatetime"].to_numpy().astype("datetime64[m]").astype(np.int64) + PAY_SHIFT[(country, name)],
            "amount": p["amount"].to_numpy(), "processor": p["paymentProcessor"].str.lower().str.replace("-", "").to_numpy(),
            "table": name}))
    return pd.concat(parts, ignore_index=True)


def runouts(gap_account, gap_last, offset_h, pay_key):
    """True for gaps whose first slot with a row again starts within PAY_WINDOW of a top-up by the same account."""
    back = (gap_last + 1) * 15 - 60 * offset_h            # UTC minute at which readings resume
    key = gap_account.astype(np.int64) * 10**9 + back
    i = np.searchsorted(pay_key, key + PAY_WINDOW[0])
    hit = np.zeros(len(key), bool)
    ok = i < len(pay_key)
    hit[ok] = pay_key[i[ok]] <= key[ok] + PAY_WINDOW[1]
    return hit, back


def lag_check(gap_account, back, pay_key):
    """Hours from the nearest top-up (UTC) to the time readings resume, for gaps with a top-up within 6 hours:
    {lag in whole hours: gaps}. With the right time zones the mode is 0."""
    key = gap_account.astype(np.int64) * 10**9 + back
    i = np.clip(np.searchsorted(pay_key, key), 1, max(1, len(pay_key) - 1))
    if not len(pay_key):
        return {}
    near = np.where(np.abs(pay_key[i] - key) < np.abs(pay_key[i - 1] - key), pay_key[i], pay_key[i - 1])
    lag = key - near
    lag = lag[np.abs(lag) <= 360]
    return {int(k): int(v) for k, v in zip(*np.unique(np.floor((lag + 30) / 60).astype(int), return_counts=True))}


def per_day(gap_account, gap_first, gap_last, is_runout):
    """Missing slots of each (account, local day), split into credit run-outs and other gaps."""
    d0, d1 = gap_first // 96, gap_last // 96
    reps = (d1 - d0 + 1).astype(np.int64)
    idx = np.repeat(np.arange(len(d0)), reps)
    day = d0[idx] + np.arange(len(idx)) - np.repeat(np.cumsum(reps) - reps, reps)
    slots = np.minimum(gap_last[idx], day * 96 + 95) - np.maximum(gap_first[idx], day * 96) + 1
    frame = pd.DataFrame({"account": gap_account[idx], "day": day, "runout_slots": np.where(is_runout[idx], slots, 0),
                          "other_missing_slots": np.where(is_runout[idx], 0, slots)})
    return frame.groupby(["account", "day"], as_index=False).sum()


def to_date(day):
    return (EPOCH + pd.to_timedelta(np.asarray(day), unit="D")).date


def household(r, country, project, labels, span, paid, rate):
    dataset, tz = COUNTRIES[country]
    site, acct = r["projectName"], r["customerAccountNumber"]
    state, kind = SITES[site]
    grid = "solar-diesel hybrid mini-grid" if (project["dieselPowerOutputkva"] or 0) > 0 else "solar mini-grid"
    n, split = household_size(r)
    first, last = span
    tariff = str(r["tariff"]).strip() if pd.notna(r["tariff"]) and str(r["tariff"]).strip() else None
    exclude = []
    if tariff and not residential_tariff(tariff):
        exclude.append(f"non-residential tariff: {tariff}")
    other = sorted({str(t) for t in labels["tariff"] if not residential_tariff(t)})
    if other:
        exclude.append(f"readings on a non-residential tariff: {', '.join(other)}")
    if set(labels["meter_type"]) != {"customer"}:
        exclude.append(f"readings meter_type: {', '.join(sorted(set(labels['meter_type'])))}")
    facts = [f"place: {site}, {state}, {country} ({kind}, supplied by a {grid})", "customer category: residential connection"]
    if n is not None:
        facts.append(f"household size recorded at sign-up: {n} people" + (f" ({split[0]} male, {split[1]} female)" if split else ""))
    gender = str(r["gender"]).strip().lower() if pd.notna(r["gender"]) else ""
    if gender in ("male", "female"):
        facts.append(f"account holder: {gender}")
    created = pd.Timestamp(r["createdTime"]) if pd.notna(r["createdTime"]) else None
    if created is not None and created.date() <= first + pd.Timedelta(days=31):
        facts.append(f"signed up for a connection in {created:%B %Y}")
    facts.append(f"metered in this dataset from {first:%B %Y} to {last:%B %Y}")
    if tariff:
        facts.append(f"tariff plan: {tariff}")
    facts.append("postpaid meter" if r["isPostpaid"] == 1 else "prepaid smart meter: electricity credit is bought in advance "
                 "with mobile money and the supply stops when the credit runs out")
    facts.append("the dataset records no survey beyond the household size: ages, occupations, dwelling and appliances are "
                 "unknown" if n is not None else
                 "the dataset records no survey: household size, members, dwelling and appliances are unknown")
    lat, lon = round(float(project["lat"]), 4), round(float(project["long"]), 4)
    meter = str(r["meterType"]).strip() if pd.notna(r["meterType"]) else ""
    return Household(
        id=f"{dataset}:{acct}", dataset=dataset, source_id=acct, country=country, region=site, timezone=tz,
        latitude=lat, longitude=lon, device_region="MG", n_people=n, members=[Member(id=f"P{i + 1}") for i in range(n or 0)],
        facts=facts,
        meta={"site": site, "state": state, "kind": kind, "base_station": r["meteringBaseStation"], "weather": slug(site),
              "tariff": tariff, "readings_tariff": sorted(set(map(str, labels["tariff"]))), "tariff_rate_per_kwh": rate,
              "currency": str(project["currency"]).strip(), "meter_model": meter or None,
              "created": None if created is None else created.isoformat(), "first_date": str(first), "last_date": str(last),
              "household_size_raw": {k.lower(): (None if pd.isna(r[f"householdSize{k}"]) else float(r[f"householdSize{k}"]))
                                     for k in ("Males", "Females", "Others")},
              "gender": gender or None, "payments": paid,
              "site_pv_kw": float(project["sizePv"]), "site_battery_kwh": float(project["sizeBattery"]),
              "site_diesel_kva": float(project["dieselPowerOutputkva"] or 0), "exclude": exclude})


def build(country, files, projects, stations, customers, rates):
    dataset, _ = COUNTRIES[country]
    out = PROCESSED / dataset
    out.mkdir(parents=True, exist_ok=True)
    sites = set(projects.index[projects["country"] == country])
    cust = customers[customers["projectName"].isin(sites)].copy()
    cust["residential"] = (cust["customerType"] == "Residential") & (cust["meterRole"].str.strip().str.lower() == "customer meter")
    codes = cust.loc[cust["residential"], "customerAccountNumber"].tolist()
    pays = payments(country, codes)
    pay_key = np.sort(pays["account"].to_numpy(np.int64) * 10**9 + pays["minute"].to_numpy())
    hourly, missing, labels, stats, spans, site_days = [], [], [], {}, [], {}
    station_files = [f for f in files if stations.loc[station_of(f), "projectName"] in sites]
    other_codes = set(customers["customerAccountNumber"]) - set(codes)
    for f in station_files:
        station = station_of(f)
        site = stations.loc[station, "projectName"]
        offset = int(stations.loc[station, "timezoneOffsetUtc"])
        column = pq.read_table(f, columns=["meter_customer_code"], read_dictionary=["meter_customer_code"])["meter_customer_code"]
        in_file = set().union(*(chunk.dictionary.to_pylist() for chunk in column.chunks))
        account, minute, energy, observed, uniform, lab = read_site(f, codes)
        frame, acc, q, counts = site_hours(account, minute, energy, observed, offset)
        ga, g0, g1 = gaps(acc, q)
        hit, back = runouts(ga, g1, offset, pay_key)
        first_q = np.minimum.reduceat(q, np.flatnonzero(np.r_[True, acc[1:] != acc[:-1]])) if len(q) else q
        last_q = np.maximum.reduceat(q, np.flatnonzero(np.r_[True, acc[1:] != acc[:-1]])) if len(q) else q
        spans.append(pd.DataFrame({"account": np.unique(acc), "first": first_q // 96, "last": last_q // 96}))
        profile = frame.groupby("hour")["kwh"].mean() * 1000 if len(frame) else pd.Series(dtype=float)
        counts.update({"site": site, "utc_offset_h": offset, "accounts_in_file": len(in_file),
                       "mean_wh_by_local_hour": [round(float(v), 1) for v in profile.reindex(range(24))],
                       "peak_local_hour": int(profile.idxmax()) if len(profile) else None,
                       "gap_end_minus_top_up_hours": lag_check(ga, back, pay_key),
                       "residential_accounts": int(len(np.unique(account))),
                       "accounts_without_customer_record": len(in_file - set(codes) - other_codes),
                       "uniform_rows": int(uniform.sum()), "gaps_without_rows": int(len(ga)),
                       "slots_without_rows": int((g1 - g0 + 1).sum()), "runout_gaps": int(hit.sum()),
                       "runout_slots": int((g1 - g0 + 1)[hit].sum())})
        stats[station] = counts
        print(json.dumps({"station": station, **counts}), flush=True)
        hourly.append(frame)
        missing.append(per_day(ga, g0, g1, hit))
        labels.append(lab)
        lo, hi = site_days.get(site, (np.inf, -np.inf))
        site_days[site] = (min(lo, minute.min() // 1440), max(hi, minute.max() // 1440)) if len(minute) else (lo, hi)
    span = pd.concat(spans).groupby("account").agg(first=("first", "min"), last=("last", "max"))
    labels = pd.concat(labels)
    by_account = {a: g for a, g in labels.groupby("account")}
    paid = pays.groupby("account").agg(n=("amount", "size"), total=("amount", "sum"), median=("amount", "median"))
    pay_tables = pays.groupby(["account", "table"]).size().unstack(fill_value=0)
    households = []
    for i, r in cust[cust["residential"]].reset_index(drop=True).iterrows():
        a = i                                                  # codes follow the same order
        if a not in span.index:
            continue                                           # no readings in the clean product
        p = paid.loc[a] if a in paid.index else None
        households.append(household(
            r, country, projects.loc[r["projectName"]], by_account[a],
            (to_date([span.loc[a, "first"]])[0], to_date([span.loc[a, "last"]])[0]),
            None if p is None else {"top_ups": int(pay_tables.loc[a].max()), "median_amount": round(float(p["median"]), 2)},
            rates.get((r["meteringBaseStation"], str(r["tariff"]).strip()))))
    write_households(households, out / "households.jsonl")
    home_of = np.array([f"{dataset}:{c}" for c in codes], dtype=object)
    table = pd.concat(hourly, ignore_index=True)
    table = pd.DataFrame({"home": home_of[table["account"].to_numpy()], "date": to_date(table["day"]), "hour": table["hour"],
                          "kwh": table["kwh"], "n_observed": table["n_observed"]}).sort_values(["home", "date", "hour"], ignore_index=True)
    table.to_parquet(out / "hourly.parquet", index=False)
    miss = pd.concat(missing, ignore_index=True).groupby(["account", "day"], as_index=False).sum()
    miss = pd.DataFrame({"home": home_of[miss["account"].to_numpy()], "date": to_date(miss["day"]),
                         "runout_slots": miss["runout_slots"].astype(np.int16),
                         "other_missing_slots": miss["other_missing_slots"].astype(np.int16)})
    miss.to_parquet(out / "credit_runout.parquet", index=False)
    kept = {h.source_id for h in households}
    cust["status"] = np.where(cust["customerAccountNumber"].isin(kept), "kept",
                              np.where(cust["residential"], "residential without readings", "not residential"))
    label = cust["customerType"].fillna("(no type: " + cust["meterRole"].fillna("?") + ")")
    left = cust[cust["status"] == "not residential"]
    region = {h.id: h.region for h in households}
    homes_with_hours = pd.Series(table["home"].unique()).map(region).value_counts()
    summary = {
        "dataset": dataset, "households": len(households), "with_household_size": sum(h.n_people is not None for h in households),
        "excluded_by_meta": sum(bool(h.meta["exclude"]) for h in households),
        "exclude_reasons": pd.Series([e.split(":")[0] for h in households for e in h.meta["exclude"]]).value_counts().to_dict(),
        "homes_with_hours": int(table["home"].nunique()), "hours": len(table),
        "hours_all_four_observed": int((table["n_observed"] == 4).sum()),
        "first_date": str(table["date"].min()), "last_date": str(table["date"].max()),
        "customers": len(cust), "residential_without_readings": int((cust["status"] == "residential without readings").sum()),
        "left_out_not_residential": label[left.index].value_counts().to_dict(),
        "by_site": {s: {"customers": int((cust["projectName"] == s).sum()), "kept": int(((cust["projectName"] == s) & (cust["status"] == "kept")).sum()),
                        "residential_without_readings": int(((cust["projectName"] == s) & (cust["status"] == "residential without readings")).sum()),
                        "not_residential": label[left.index[left["projectName"] == s]].value_counts().to_dict(),
                        "homes_with_hours": int(homes_with_hours.get(s, 0))}
                    for s in sorted(cust["projectName"].unique())},
        "runout_home_days": int((miss["runout_slots"] > 0).sum()), "other_missing_home_days": int((miss["other_missing_slots"] > 0).sum()),
        "stations": stats,
        "weather": {slug(s): [round(float(projects.loc[s, "lat"]), 4), round(float(projects.loc[s, "long"]), 4),
                              str(to_date([lo - 40])[0]), str(to_date([hi + 1])[0])] for s, (lo, hi) in sorted(site_days.items())}}
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k not in ("stations", "by_site")}, indent=2, default=str), flush=True)
    return summary


def main(only=None):
    projects = pd.read_parquet(RAW / "minigridprojects.parquet").set_index("projectName")
    stations = pd.read_parquet(RAW / "meteringbasestations.parquet").set_index("meteringBaseStation")
    customers = pd.read_parquet(RAW / "customers.parquet")
    customers["customerType"] = customers["customerType"].str.strip()
    rates = {(b, n): float(v) for b, n, v in pd.read_parquet(RAW / "meteringplatformtariffs.parquet")[
        ["meteringBaseStation", "name", "totalRate"]].itertuples(index=False)}
    files = reading_files(only)
    for country in COUNTRIES:
        build(country, files, projects, stations, customers, rates)


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
