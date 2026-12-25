"""WattCouncil (Takrouri et al., BuildSys 2026, arXiv:2607.10720): a council of LLMs that writes the hourly kWh directly.

A port of stage 3 (consumption) of the published code: the council loop, the role classes, the JSON extraction and the
stage-3 output contract. Prompts and schema are copied unchanged into prompts/ and schemas/ (SOURCE_SHA256.txt).

Loop per profile, at most 3 attempts: generator -> cultural auditor -> physical auditor -> CEO. ACCEPT returns the
profile; REGENERATE_PARTIAL sends it to the editor, checks the edit mechanically and lets the approver accept it (else
the next attempt regenerates with guidance); REGENERATE_FULL regenerates with the CEO's guidance and appends its rule to
the run's knowledge base, which later generator prompts include. A deterministic output contract (household and member
ids, 24 non-negative hours per series) blocks acceptance and sends violations back.

What changes for a real household, so that WattCouncil gets the same information as our planner:
- stage 1 (synthetic families) is replaced by the real household, written in WattCouncil's family format (members with
  role and work modality, home type, household type, appliances, work regime, daytime occupancy) plus the same survey
  facts, systems and recorded device counts the planner sees;
- stage 2 (generated weather) is replaced by the real ERA5 weather of each simulated date, in WattCouncil's weather
  format (temperature, humidity, diffuse and direct radiation; min, max and 24 hourly values);
- the season is the dataset's own season name, and the schema's season enum lists the dataset's seasons.
The household total is the sum of every member's hourly kWh plus heating and cooling, as in the paper.

Models: generator google/gemini-2.5-flash (temperature 0.7, 16000 tokens), cultural auditor Llama-4-Maverick (0.3,
4000), physical auditor Claude Sonnet (0.3, 4000), CEO Qwen2.5-72B (0.4, 4000), editor Llama-3.3-70B-Turbo (0.4, 16000),
approver Mistral-Small-3.2-24B (0.3, 4000); top_p 1, no penalties. DeepInfra has retired two of them, so ROLES names
their replacements: google/gemma-4-31B-it-turbo for Maverick (DeepInfra's own replacement) and
anthropic/claude-sonnet-4-6 for Claude Sonnet 4. The editor is Qwen/Qwen2.5-72B-Instruct (the CEO's model) because
DeepInfra served the Llama model at about one token a second; the editor only applies the CEO's fixes, and the approver
still checks every edit.
"""
import ast
import hashlib
import json
import math
import re
import threading
from pathlib import Path
from string import Template

import numpy as np

HERE = Path(__file__).resolve().parent
PROMPTS, SCHEMAS = HERE / "prompts", HERE / "schemas"
STAGE = "stage3_consumption"
MAX_ATTEMPTS = 3
ROLES = {
    "generator": ("google/gemini-2.5-flash", 0.7, 16000),
    "auditor_cultural": ("google/gemma-4-31B-it-turbo", 0.3, 4000),      # replaces retired Llama-4-Maverick
    "auditor_physical": ("anthropic/claude-sonnet-4-6", 0.3, 4000),       # replaces retired claude-4-sonnet
    "ceo": ("Qwen/Qwen2.5-72B-Instruct", 0.4, 4000),
    "editor": ("Qwen/Qwen2.5-72B-Instruct", 0.4, 16000),                  # replaces Llama-3.3-70B-Turbo
    "approver": ("mistralai/Mistral-Small-3.2-24B-Instruct-2506", 0.3, 4000),
}
EXTRA = {"top_p": 1.0, "frequency_penalty": 0, "presence_penalty": 0}


def _stop_errors():
    from pvs.agents.llm import BillingError, BudgetExceeded, ServedModelMismatch
    return (BudgetExceeded, BillingError, ServedModelMismatch)


STOP = _stop_errors()                                   # never swallowed: they end the run


# ---------------------------------------------------------------- utilities copied from the published code
def extract_json(text):
    """council/utils.py extract_json, unchanged."""
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)
    json_match = re.search(r'```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```', text, re.DOTALL)
    if json_match:
        return json_match.group(1).strip()
    start_markers = [(text.find('['), '['), (text.find('{'), '{')]
    start_markers = [(idx, marker) for idx, marker in start_markers if idx != -1]
    if start_markers:
        start_idx, start_marker = min(start_markers)
        end_marker = ']' if start_marker == '[' else '}'
        end_idx = text.rfind(end_marker)
        if end_idx > start_idx:
            return text[start_idx:end_idx + 1].strip()
    json_match = re.search(r'({\s*".*?})', text, re.DOTALL)
    if json_match:
        return json_match.group(1)
    try:
        start_markers = [(text.find('['), '['), (text.find('{'), '{')]
        start_markers = [(idx, marker) for idx, marker in start_markers if idx != -1]
        if start_markers:
            start_idx, start_marker = min(start_markers)
            end_marker = ']' if start_marker == '[' else '}'
            end_idx = text.rfind(end_marker)
            if end_idx > start_idx:
                return json.dumps(ast.literal_eval(text[start_idx:end_idx + 1]))
    except Exception:
        pass
    return text.strip()


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _hourly_issues(entries, path):
    if not isinstance(entries, list) or len(entries) != 24:
        return [f"{path} must contain exactly 24 hourly entries"]
    issues = []
    hours = [row.get("hour") if isinstance(row, dict) else None for row in entries]
    if any(type(hour) is not int for hour in hours) or sorted(hours) != list(range(24)):
        issues.append(f"{path} must contain every integer hour 0..23 exactly once")
    for index, row in enumerate(entries):
        if not isinstance(row, dict):
            issues.append(f"{path}[{index}] must be an object")
            continue
        value = row.get("consumption_kwh")
        if not _finite(value) or value < 0:
            issues.append(f"{path}[{index}].consumption_kwh must be finite and nonnegative")
        if not (isinstance(row.get("action"), str) and row["action"].strip()):
            issues.append(f"{path}[{index}].action must be a nonempty string")
    return issues


class Contract:
    """utils/generation_contracts.py StageOutputContract for stage3_consumption (season kept as given)."""

    def __init__(self, variables, family):
        self.variables, self.family = variables, family

    @property
    def instructions(self):
        expected = {k: self.variables[k] for k in ("country", "season", "day_type")}
        expected["household_id"] = self.family["household_id"]
        expected["member_ids"] = [m["member_id"] for m in self.family["members"]]
        return ("OUTPUT CONTRACT (checked mechanically before saving): " + json.dumps(expected, ensure_ascii=False)
                + ". Copy source household_id and every member_id exactly, preserving all punctuation; "
                "do not invent, remove, duplicate, or normalize identifiers. Match the requested "
                "country, season, day type, and demographic constraints. Every hourly series must "
                "contain hours 0..23 exactly once; loads must be finite and nonnegative. Weather "
                "hourly values must lie within their declared min/max; humidity must be 0..100 "
                "and solar radiation nonnegative. Return the complete stage JSON schema.")

    def validate(self, data):
        if not isinstance(data, dict):
            return ["Stage output must be one JSON object"]
        issues = []
        for field in ("country", "season", "day_type"):
            if data.get(field) != self.variables[field]:
                issues.append(f"{field} must equal {json.dumps(self.variables[field])} exactly")
        if data.get("household_id") != self.family["household_id"]:
            issues.append(f"household_id must equal {json.dumps(self.family['household_id'])} exactly")
        members = data.get("members")
        if not isinstance(members, list) or not members:
            issues.append("members must be a nonempty array")
            members = []
        ids = [m.get("member_id") if isinstance(m, dict) else None for m in members]
        expected = [m["member_id"] for m in self.family["members"]]
        if any(not (isinstance(v, str) and v.strip()) for v in ids) or sorted(x for x in ids if isinstance(x, str)) != sorted(expected):
            issues.append("members must contain each source member_id exactly once: " + json.dumps(expected))
        for index, member in enumerate(members):
            issues.extend(_hourly_issues(member.get("hourly_activities") if isinstance(member, dict) else None,
                                         f"members[{index}].hourly_activities"))
        hvac = data.get("hvac")
        for kind in ("heating", "cooling"):
            issues.extend(_hourly_issues(hvac.get(kind) if isinstance(hvac, dict) else None, f"hvac.{kind}"))
        return issues


def household_kwh(data):
    """24 hourly household kWh: every member plus heating and cooling."""
    total = np.zeros(24)
    series = [m["hourly_activities"] for m in data["members"]] + [data["hvac"]["heating"], data["hvac"]["cooling"]]
    for entries in series:
        for row in entries:
            total[row["hour"]] += row["consumption_kwh"]
    return total


# ---------------------------------------------------------------- the council
class Council:
    def __init__(self, llm, seasons, knowledge_base):
        self.llm, self.kb_path = llm, Path(knowledge_base)
        self._kb_lock = threading.Lock()
        schema = json.loads((SCHEMAS / "stage3_consumption.json").read_text())
        schema["properties"]["season"]["enum"] = list(seasons)
        self.schema = json.dumps(schema, indent=2)
        self.read = lambda rel: (PROMPTS / rel).read_text()

    def _call(self, role, system, user, seed=None):
        model, temperature, max_tokens = ROLES[role]
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        reply = self.llm.chat(model, messages, temperature=temperature, max_tokens=max_tokens, seed=seed, extra=EXTRA)
        self.trace.append({"role": role, "model": model, "served": reply.served_model, "tokens": [reply.input_tokens, reply.output_tokens],
                           "cost_usd": reply.cost_usd, "cached": reply.cached, "finish": reply.finish_reason})
        return reply.text

    def _generate(self, variables, seed):
        user = Template(self.read(f"{STAGE}/user.txt")).safe_substitute(**{**variables, "SCHEMA": self.schema})
        if "regeneration_guidance" in variables:
            user += f"\n\nIMPORTANT GUIDANCE FOR REGENERATION:\n{variables['regeneration_guidance']}"
        with self._kb_lock:
            knowledge = self.kb_path.read_text().strip() if self.kb_path.exists() else ""
        if knowledge:
            user += f"\n\nLESSONS LEARNED FROM PREVIOUS ATTEMPTS (MUST FOLLOW):\n{knowledge}"
        return extract_json(self._call("generator", self.read(f"{STAGE}/system.txt"), user, seed=seed))

    def _audit(self, kind, output, context):
        stage_specific = self.read(f"{STAGE}/auditor_{kind}.txt").strip()
        formatted = "\n".join(f"- {k.replace('_', ' ').title()}: {v}" for k, v in context.items() if v) or "- No additional context"
        key = "stage_specific_criteria" if kind == "cultural" else "stage_specific_constraints"
        user = Template(self.read(f"auditor_{kind}/user.txt")).safe_substitute(
            stage=STAGE, generated_output=output, context=formatted, **{key: stage_specific})
        text = self._call(f"auditor_{kind}", self.read(f"auditor_{kind}/system.txt"), user)
        try:
            return json.loads(extract_json(text))
        except json.JSONDecodeError:
            return ({"issues_found": True, "issue_descriptions": ["Failed to parse audit report"], "severity": "HIGH"}
                    if kind == "cultural" else
                    {"violations_found": True, "violated_constraints": ["Failed to parse audit report"], "severity": "HIGH"})

    def _ceo(self, output, cultural, physical):
        user = Template(self.read("ceo/user.txt")).safe_substitute(
            stage=STAGE, generated_output=json.dumps(output, separators=(',', ':')),
            cultural_audit=json.dumps(cultural, separators=(',', ':')), physical_audit=json.dumps(physical, separators=(',', ':')),
            stage_specific_considerations=self.read(f"{STAGE}/ceo.txt"))
        text = self._call("ceo", self.read("ceo/system.txt"), user)
        try:
            return json.loads(extract_json(text))
        except json.JSONDecodeError:
            return {"decision": "REGENERATE_FULL", "reason": "Failed to parse CEO decision",
                    "regeneration_guidance": "Please regenerate with valid JSON format"}

    def _edit(self, output, guidance):
        user = Template(self.read("editor_json/user.txt")).safe_substitute(original_json=output, fix_guidance=guidance)
        return extract_json(self._call("editor", self.read("editor_json/system.txt"), user))

    def _approve(self, old, new, guidance):
        user = Template(self.read("approver/user.txt")).safe_substitute(stage=STAGE, old_output=old, new_output=new, guidance=guidance)
        text = self._call("approver", self.read("approver/system.txt"), user)
        try:
            return json.loads(extract_json(text))
        except json.JSONDecodeError:
            return {"decision": "REGENERATE_FULL", "reason": "Failed to parse Approver verification decision",
                    "regeneration_guidance": "Please regenerate with valid JSON format"}

    def profile(self, variables, family, seed):
        """One consumption profile through the council: (data or None, trace)."""
        self.trace = []
        variables = dict(variables)
        contract = Contract(variables, family)
        context = {"country": variables["country"], "season": variables["season"], "family_id": variables["family_id"],
                   "output_contract": contract.instructions}
        correction = lambda issues: "Correct these deterministic output-contract violations:\n" + "\n".join(f"- {i}" for i in issues[:40])  # noqa: E731
        for attempt in range(MAX_ATTEMPTS):
            gen_vars = dict(variables)
            gen_vars["regeneration_guidance"] = "\n\n".join(filter(None, (contract.instructions, variables.get("regeneration_guidance", ""))))
            try:
                output = self._generate(gen_vars, seed)
                data = json.loads(extract_json(output))
            except json.JSONDecodeError as e:
                variables["regeneration_guidance"] = f"Return valid complete JSON. Previous parsing error: {e}"
                self.trace.append({"attempt": attempt + 1, "event": "invalid JSON"})
                continue
            except STOP:
                raise
            except Exception as e:                       # pipeline.py: "Generation failed" -> next attempt
                self.trace.append({"attempt": attempt + 1, "event": f"generation failed: {type(e).__name__}: {str(e)[:200]}"})
                continue
            issues = contract.validate(data)
            cultural = self._audit("cultural", output, context)
            physical = dict(self._audit("physical", output, context))
            physical["output_contract"] = contract.instructions
            if issues:
                physical.update(violations_found=True, severity="HIGH",
                                violated_constraints=list(physical.get("violated_constraints") or []) + issues,
                                deterministic_contract_violations=issues)
            decision = self._ceo(output, cultural, physical)
            kind = decision.get("decision", "UNKNOWN")
            if issues:
                decision = dict(decision)
                kind = "REGENERATE_PARTIAL" if kind == "ACCEPT" else kind
                decision["regeneration_guidance"] = "\n\n".join(filter(None, (decision.get("regeneration_guidance", ""), correction(issues))))
                variables["regeneration_guidance"] = decision["regeneration_guidance"]
            self.trace.append({"attempt": attempt + 1, "decision": kind, "contract_issues": len(issues),
                               "cultural": cultural.get("severity"), "physical": physical.get("severity")})
            if kind == "ACCEPT":
                return data, self.trace
            if kind == "REGENERATE_PARTIAL":
                guidance = "\n\n".join(filter(None, (decision.get("regeneration_guidance", ""), contract.instructions)))
                old = output
                try:
                    output = self._edit(output, guidance)
                except STOP:
                    raise
                except Exception as e:                   # pipeline.py: "Editor failed" -> next attempt (full regeneration)
                    self.trace.append({"attempt": attempt + 1, "event": f"editor failed: {type(e).__name__}: {str(e)[:200]}"})
                    continue
                try:
                    data = json.loads(extract_json(output))
                except Exception as e:
                    variables["regeneration_guidance"] = f"Return complete valid JSON; the previous edit could not be parsed: {e}"
                    continue
                edit_issues = contract.validate(data)
                if edit_issues:
                    variables["regeneration_guidance"] = correction(edit_issues)
                    continue
                try:
                    verdict = self._approve(old, output, guidance)
                except STOP:
                    raise
                except Exception as e:                   # treated like an editor failure in pipeline.py
                    self.trace.append({"attempt": attempt + 1, "event": f"approver failed: {type(e).__name__}: {str(e)[:200]}"})
                    continue
                self.trace.append({"attempt": attempt + 1, "approver": verdict.get("decision")})
                if verdict.get("decision") == "ACCEPT":
                    return data, self.trace
                variables["regeneration_guidance"] = guidance + f"\nPrevious edit was rejected by the approver: {verdict.get('reason', '')}"
            elif kind == "REGENERATE_FULL":
                if decision.get("regeneration_guidance"):
                    variables["regeneration_guidance"] = decision["regeneration_guidance"]
                    rule = (decision.get("knowledge_base_rule") or "").strip()
                    if rule:
                        with self._kb_lock, open(self.kb_path, "a") as f:
                            f.write(f"\n- [RULE: {STAGE}] {rule}")
        return None, self.trace


# ---------------------------------------------------------------- inputs from a real household and real weather
def _modality(member, usage):
    work, home = member.work_status, (usage.get("member_home_hours") or {}).get(member.id)
    if member.group == "child":
        return "student" if member.age_band and str(member.age_band).isdigit() and int(member.age_band) >= 5 else "not-employed"
    if work == "student":
        return "student"
    if work == "retired":
        return "retired"
    if work == "employed":
        return "remote" if home is not None and home >= 120 else "office"
    return "not-employed"


def family(household):
    """The real household in WattCouncil's Stage-1 family format, plus the planner's survey facts."""
    usage = household.meta.get("usage") or {}
    groups = {m.group for m in household.members}
    kind = "alone" if len(household.members) == 1 else "with_kids" if "child" in groups else "adults_only"
    dwelling = (household.dwelling.type or "").lower()
    home = ("Apartment" if any(w in dwelling for w in ("flat", "apartment", "condominium")) else
            "Terraced house" if any(w in dwelling for w in ("row", "terrace", "attached", "annex")) else
            "Semi-detached house" if any(w in dwelling for w in ("semi", "twin")) else
            "Bungalow" if "bungalow" in dwelling else "Detached house")
    members = []
    for m in household.members:
        role = ", ".join(x for x in (m.note, f"age {m.age_band}" if m.age_band else None) if x) or m.group
        members.append({"member_id": m.id, "role": role, "work_modality": _modality(m, usage)})
    home_hours = usage.get("member_home_hours") or {}
    adults = [m for m in household.members if m.group != "child"]
    at_home = [home_hours.get(m.id, 0) >= 120 for m in adults if m.id in home_hours]
    day_adults = household.meta.get("day_adults")
    share = (sum(at_home) / len(at_home)) if at_home else ((day_adults / max(1, len(adults))) if day_adults is not None else 0.5)
    head = next((m for m in household.members if m.group != "child"), None)
    status = household.meta.get("employment_chief_earner") or (
        "employee" if head and head.work_status == "employed" else "retired" if head and head.work_status == "retired" else "unemployed")
    return {
        "family_type": {"alone": "Single person", "adults_only": "Adults only", "with_kids": "Family with children"}[kind],
        "household_id": household.id, "country": household.country, "members": members, "home_type": home,
        "household_type": kind, "num_people": len(household.members),
        "chief_income_earner_status": status if status in ("employee", "self-employed", "unemployed", "retired") else "employee",
        "appliances": [f"{k.replace('_', ' ')} x{n}" for k, n in sorted(household.devices.items()) if n],
        "household_work_regime": "mostly_home" if share >= 0.67 else "mostly_out" if share <= 0.33 else "mixed",
        "weekday_daytime_occupancy_level": "high" if share >= 0.67 else "low" if share <= 0.33 else "partial",
        # the same information our planner gets (same text):
        "survey_facts": list(household.facts),
        "systems": household.systems.model_dump(),
    }


def weather(household, day, season):
    """The ERA5 weather of one date in WattCouncil's weather format (local clock hours)."""
    from pvs.data import weather as WX
    frame = WX.load(WX.name_for(household.latitude, household.longitude)).set_index("time_utc").tz_convert(household.timezone)
    local = frame[frame.index.date == day]
    hourly = local.groupby(local.index.hour)[["temperature_c", "humidity_pct", "dhi_wm2", "direct_wm2"]].mean() \
        .reindex(range(24)).interpolate(limit_direction="both")
    signal = lambda col, nd=1: {"min": round(float(hourly[col].min()), nd), "max": round(float(hourly[col].max()), nd),  # noqa: E731
                                "hourly_profile": [round(float(v), nd) for v in hourly[col]]}
    return {"country": household.country, "year": day.year, "season": season, "date": day.isoformat(),
            "weather_data": {"temperature": signal("temperature_c"), "humidity": signal("humidity_pct", 0),
                             "solar_radiation_diffuse": signal("dhi_wm2", 0), "solar_radiation_direct": signal("direct_wm2", 0)}}


def variables(household, task, day, fam):
    """main.py consumption_variables for one real household-day."""
    w = weather(household, day, task["season"])
    work_regime = {"household_work_regime": fam["household_work_regime"],
                   "weekday_daytime_occupancy_level": fam["weekday_daytime_occupancy_level"], "members": fam["members"]}
    return {"country": household.country, "season": task["season"], "year": str(day.year),
            "family_id": f"{fam['household_id']} ({task['day_type']})", "day_type": task["day_type"],
            "family_data": json.dumps(fam, separators=(',', ':')), "weather_hourly": json.dumps(w, separators=(',', ':')),
            "household_id": fam["household_id"], "household_composition": json.dumps(fam["members"], separators=(',', ':')),
            "work_regime": json.dumps(work_regime, separators=(',', ':'))}


def seed(*key):
    """main.py task_seed: a stable seed per profile."""
    digest = hashlib.sha256(json.dumps([20261127, *key]).encode()).digest()
    return int.from_bytes(digest[:4], "big") % 999999 + 1
