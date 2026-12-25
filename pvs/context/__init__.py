"""Country cards: what is typical for households of a dataset's place and period, from public sources (behaviour,
ownership, practices, supply, calendar, climate), for the planner to read before it writes a behaviour model.

Each card is one Markdown file per country in cards/ (Tier A, the only tier the planner sees), with the national
time-use statistics (<code>_tierB.md), consumption figures (<code>_tierC.md, never shown to the planner) and the sources
(<code>_sources.md) beside it. Card line format (one fact per bullet):

    - [<tags>] {P} <fact> (S1,S2)
    - <YYYY-MM-DD>[..<YYYY-MM-DD>] [<tags>] <event>: <what households do> (S3)     (Calendar section only)

<tags> is "all" or strata from the card's "strata:" line and/or season names; {P} marks figures from surveys that may
include the evaluation homes (they can be left out). For one plan the card is filtered to the household's stratum, the
plan's season and the calendar events on or near the plan's dates; tags, {P} marks and source keys are removed, so the
LLM reads only the facts.
"""
import hashlib
import re
from datetime import date, timedelta
from pathlib import Path

CARDS = Path(__file__).resolve().parent / "cards"
DATASET_CARD = {"emarc": "IN", "reconsl": "LK", "ceew": "INU", "precon": "PK", "minigrid_ke": "KE", "minigrid_ng": "NG",
                "ideal": "UK", "goiener": "ES", "camsl": "JP", "ecd_uy": "UY", "delm_za": "ZA"}
CALENDAR_SLACK = timedelta(days=3)          # an event this close to a planned day counts
_BULLET = re.compile(r"^- (?:(\d{4}-\d{2}-\d{2})(?:\.\.(\d{4}-\d{2}-\d{2}))?\s+)?\[([^\]]*)\]\s*(\{P\})?\s*(.*)$")
_KEYS = re.compile(r"\s*\(\s*S\d+\w*(?:\s*[,;]\s*S\d+\w*)*\s*\)")


def season_tag(season):
    return re.sub(r"[^a-z0-9]", "", season.lower())


def path_for(household):
    code = DATASET_CARD.get(household.dataset)
    return CARDS / f"{code}.md" if code else None


def card(household, season, dates, drop_p=False):
    """The card text for one household and plan ('' when the dataset has no card)."""
    path = path_for(household)
    if path is None or not path.exists():
        return ""
    lines = path.read_text().splitlines()
    title = lines[0].lstrip("# ").strip()
    strata = dict(part.strip().split("=", 1) for part in lines[1].split(":", 1)[1].split(";") if part.strip())
    if household.region not in strata:
        raise KeyError(f"{path.name}: no stratum for region {household.region!r}")
    stratum, all_strata, plan_season = strata[household.region], set(strata.values()), season_tag(season)
    days = sorted(dates)
    sections, current = [], None
    for line in lines[2:]:
        if line.startswith("## "):
            current = (line[3:].strip(), [])
            sections.append(current)
            continue
        m = _BULLET.match(line.strip())
        if not m or current is None:
            continue
        start, end, tags, p, text = m.groups()
        tags = {t.strip() for t in tags.split(",") if t.strip()}
        if p and drop_p:
            continue
        strata_tags, season_tags = tags & all_strata, tags - all_strata - {"all"}
        if strata_tags and stratum not in strata_tags:
            continue
        if season_tags and plan_season not in season_tags:
            continue
        if start:
            first, last = date.fromisoformat(start), date.fromisoformat(end or start)
            if not any(first - CALENDAR_SLACK <= d <= last + CALENDAR_SLACK for d in days):
                continue
            text = f"{start}{'..' + end if end else ''}: {text}"
        current[1].append("- " + _KEYS.sub("", text).strip())
    body = "\n".join(f"{name}:\n" + "\n".join(items) for name, items in sections if items)
    return f"{title}\n{body}" if body else ""


def digest(household):
    path = path_for(household)
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path and path.exists() else None
