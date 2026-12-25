"""Step 2 of the BuildOcc baseline (scripts/run_buildocc.py): BuildOcc's own agents over every date of every test home,
on your Qwen server. Runs in BuildOcc's environment (requirements-buildocc.txt) and uses only pvs/paths.py.

    <buildocc env>/bin/python scripts/buildocc_agents.py --servers http://127.0.0.1:8038 [--datasets ceew] [--limit 1]

Reads outputs/buildocc/configs/<dataset>/<home>.json and writes outputs/buildocc/logs/<dataset>/<home>.json after every
date, so an interrupted run continues where it stopped. BuildOcc's behaviour logic (package buildocc 1.0.1) is unchanged;
three things around it differ:
- python-dotenv is switched off before BuildOcc is imported, so that it never loads the API keys of this repository;
- BuildOcc's "ollama" provider is pointed at the vLLM servers, one per home, with Qwen's reasoning off, because the step
  models published with BuildOcc do not reason. Temperature 0 and 512 tokens as published;
- reflection uses the same model as the steps, where BuildOcc names "llama3.2" for Ollama.
A reply that BuildOcc cannot parse is asked again twice and then counts as do_nothing (counted in the log).
"""
import argparse
import json
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import dotenv

dotenv.load_dotenv = lambda *a, **k: False             # before BuildOcc is imported (see the docstring)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pvs.paths import OUTPUTS, save  # noqa: E402

from occupant_agent import OccupantAgent  # noqa: E402
from occupant_agent.agent import persona as P  # noqa: E402
from occupant_agent.environment.simulation import SimulationEnvironment  # noqa: E402
from occupant_agent.environment.state import DeviceState, RoomState  # noqa: E402
from occupant_agent.grounding.scheduler import _get_category  # noqa: E402
from occupant_agent.llm import client  # noqa: E402

WORK = OUTPUTS / "buildocc"
MODEL = "qwen3.8-27b"
_local = threading.local()


def _call_local(system, user, model, max_tokens, temperature):
    import openai
    if not hasattr(_local, "client"):
        _local.client = openai.OpenAI(base_url=f"{_local.server}/v1", api_key="local", timeout=600)
    resp = _local.client.chat.completions.create(
        model=model, max_tokens=max_tokens, temperature=temperature,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        extra_body={"chat_template_kwargs": {"enable_thinking": False}})
    return resp.choices[0].message.content or ""


client._call_ollama = _call_local
client.REFLECT_MODELS["ollama"] = MODEL


def run_home(job):
    config_file, server = job
    _local.server = server
    cfg = json.loads(config_file.read_text())
    out = WORK / "logs" / cfg["dataset"] / config_file.name
    log = json.loads(out.read_text()) if out.exists() else {"home": cfg["home"], "stratum": cfg["stratum"], "model": MODEL,
                                                           "buildocc": "1.0.1 (0db5686)", "dates": {}, "errors": 0}
    if all(d["date"] in log["dates"] for d in cfg["dates"]):
        return cfg["home"], 0, log["errors"]
    seed = cfg["seed"]
    agent = OccupantAgent.from_stratum(cfg["stratum"], seed=seed, llm_provider="ollama", llm_model=MODEL, scheduler="atus")
    persona = agent.persona
    persona.appliances = {d["id"] for d in cfg["devices"]}             # the home's devices (persona extension point)
    persona.core_memory_text = P._build_core_memory(persona)
    rooms = persona.room_ids
    first = "bedroom" if "bedroom" in rooms else rooms[0]
    sim = SimulationEnvironment(
        initial_devices=[DeviceState(device_id=d["id"], state=d["on"], power_w=d["power_w"]) for d in cfg["devices"]],
        initial_rooms=[RoomState(room_id=r, occupied=(r == first)) for r in rooms],
        thermostat_setpoint=cfg["setpoint_c"], outdoor_temp_fn=lambda t: 20.0, tou_rate_fn=lambda t: cfg["tou_rate"])
    has_hvac = any(d["id"] == "hvac" for d in cfg["devices"])
    calls = 0
    for d in cfg["dates"]:                                  # chronological; memory carries over, as one persistent agent
        if d["date"] in log["dates"]:
            continue                                        # (a resumed agent starts with an empty memory)
        start = datetime.fromisoformat(d["date"])
        temps = d["outdoor_c"]
        sim._outdoor_temp_fn = lambda t, temps=temps, start=start: temps[min(95, int((t - start).total_seconds() // 900))]
        wfh = persona.sample_wfh_today(random.Random(seed + start.toordinal()))
        steps = []
        for i in range(96):
            ts = start + timedelta(minutes=15 * i)
            hvac_on = has_hvac and any(x.device_id == "hvac" and x.state is True for x in sim.device_states)
            zone = sim.thermostat_setpoint if hvac_on else 0.5 * temps[i] + 0.5 * 21.0
            env = sim.observe(ts, zone)
            code = agent.scheduler.sample(ts)
            action, error = None, None
            for _ in range(3):
                try:
                    action = agent.step(env, atus_code=code, wfh_today=wfh)
                    calls += 1
                    break
                except Exception as e:                      # BuildOcc's JSON parse or transport error
                    error = f"{type(e).__name__}: {str(e)[:200]}"
            if action is not None:
                sim.apply(action, ts)
            else:
                log["errors"] += 1
            occ = agent._resolve_atus(code)[1]
            steps.append({"i": i, "code": code, "category": _get_category(code),
                          "occ": "away" if occ.startswith("away") else "home",
                          "room": next((r.room_id for r in sim.room_states if r.occupied), None),
                          "action": action.action_type if action else "do_nothing",
                          "target": action.target_id if action else None,
                          "on": [x.device_id for x in sim.device_states if x.state is True],
                          "setpoint_c": sim.thermostat_setpoint if has_hvac else None,
                          **({"error": error} if action is None else {})})
        log["dates"][d["date"]] = {"wfh": wfh, "steps": steps}
        save(out, json.dumps(log))
    return cfg["home"], calls, log["errors"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--servers", default="http://127.0.0.1:8038", help="one server, or a comma list that shares the homes")
    ap.add_argument("--datasets", nargs="+", metavar="DATASET")
    ap.add_argument("--limit", type=int, help="only the first homes of each dataset")
    ap.add_argument("--workers", type=int, default=24, help="homes at the same time (default 24, enough for one server)")
    args = ap.parse_args()
    servers = args.servers.split(",")
    jobs = []
    for folder in sorted((WORK / "configs").iterdir()):
        if args.datasets and folder.name not in args.datasets:
            continue
        jobs += sorted(folder.glob("*.json"))[: args.limit]
    jobs = [(p, servers[i % len(servers)]) for i, p in enumerate(jobs)]
    t0 = time.time()
    print(f"{len(jobs)} homes on {servers}", flush=True)
    with ThreadPoolExecutor(args.workers) as pool:
        for k, (home, calls, errors) in enumerate(pool.map(run_home, jobs), start=1):
            print(f"[{k}/{len(jobs)}] {home}: {calls} LLM steps, {errors} failed steps, {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    sys.exit(main())
