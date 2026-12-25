"""Chat client for an OpenAI-compatible server: "local" (your own vLLM server) or "deepinfra" (the paid DeepInfra API).

Safeguards, all on by default:
- the API key is read from the environment or the .env file and is never printed, logged or stored;
- every request and reply is kept in outputs/llm_cache under the hash of the full request, so a second run of the same
  experiment costs nothing and gives the same answer;
- PVS_LLM_CACHE_ONLY=1 allows cached replies only: a request that is not in the cache raises CacheMiss, never a call;
- paid calls stop before they can pass the budget (USD) given on the command line;
- DeepInfra replaces retired models silently, so its catalogue is read first and a retired or unknown model stops the
  run; every reply must also name the requested model, otherwise ServedModelMismatch.

Settings (environment or .env): DEEPINFRA_API_KEY; PVS_LOCAL_LLM_URL, one server or a comma list that shares the homes
(default http://127.0.0.1:8038); PVS_LOCAL_TIMEOUT_S.
"""
import hashlib
import json
import os
import random
import threading
import time
import zlib
from dataclasses import dataclass, field

import requests

from pvs.paths import OUTPUTS, save, setting

CACHE = OUTPUTS / "llm_cache"
PROVIDERS = {
    # a paid reply that times out here may still be generated and billed, so the wait is long and there is no second try
    "deepinfra": {"url": "https://api.deepinfra.com/v1/openai", "catalogue": "https://api.deepinfra.com/models/list",
                  "key": "DEEPINFRA_API_KEY", "timeout_s": 1800.0, "retry_after_timeout": False},
    # one long reasoning reply can take 25-40 minutes on a busy server
    "local": {"url": None, "catalogue": None, "key": None, "timeout_s": float(setting("PVS_LOCAL_TIMEOUT_S", 10800)),
              "retry_after_timeout": True}}


class BudgetExceeded(RuntimeError):
    pass


class ServedModelMismatch(RuntimeError):
    pass


class BillingError(RuntimeError):
    """No API key, or the provider refuses it or the account."""


class CacheMiss(RuntimeError):
    """PVS_LLM_CACHE_ONLY=1 and the request is not in the cache."""


def cache_only():
    return os.environ.get("PVS_LLM_CACHE_ONLY", "0") not in ("", "0")


def _api_key(name):
    key = setting(name)
    if not key:
        raise BillingError(f"{name} is not set. Copy .env.example to .env and put your key there, or export it (README.md)")
    return key


def _url(provider, messages):
    """The chat endpoint; with several local servers, a home's conversation always goes to the same one."""
    base = PROVIDERS[provider]["url"]
    if base is None:
        servers = [s.strip().rstrip("/") for s in setting("PVS_LOCAL_LLM_URL", "http://127.0.0.1:8038").split(",") if s.strip()]
        base = servers[zlib.crc32(messages[1]["content"].encode()) % len(servers)] + "/v1"
    return base + "/chat/completions"


def cache_path(model, messages, temperature=0.7, max_tokens=8000, seed=None, extra=None):
    """(request, cache file) of a chat request; LLM.chat reads and writes exactly this file."""
    request = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens,
               **({"seed": seed} if seed is not None else {}), **(extra or {})}
    digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
    return request, CACHE / digest[:2] / f"{digest}.json"


@dataclass
class Reply:
    text: str
    model: str
    served_model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    seconds: float
    cached: bool
    finish_reason: str | None = None


@dataclass
class LLM:
    provider: str = "local"
    budget_usd: float = 0.0
    spent_usd: float = 0.0
    retries: int = 5
    prices: dict = field(default_factory=dict)          # model -> ($ per input token, $ per output token)
    calls: int = 0
    reserved_usd: float = 0.0                           # worst-case cost of calls in flight (threads share one budget)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def _catalogue(self, model):
        if model in self.prices:
            return
        if PROVIDERS[self.provider]["catalogue"] is None:          # local server: no prices
            self.prices[model] = (0.0, 0.0)
            return
        rows = requests.get(PROVIDERS[self.provider]["catalogue"], timeout=60).json()
        entry = next((m for m in rows if m.get("model_name") == model), None)
        if entry is None:
            raise RuntimeError(f"{model} is not in the {self.provider} catalogue")
        if entry.get("deprecated"):
            raise RuntimeError(f"{model} is deprecated; {self.provider} would serve {entry.get('replaced_by')} instead")
        pricing = entry.get("pricing") or {}
        self.prices[model] = (pricing["cents_per_input_token"] / 100.0, pricing["cents_per_output_token"] / 100.0)

    def chat(self, model, messages, temperature=0.7, max_tokens=8000, seed=None, extra=None, use_cache=True):
        request, path = cache_path(model, messages, temperature, max_tokens, seed, extra)
        if use_cache and path.exists():
            saved = json.loads(path.read_text())
            return Reply(**{**saved["reply"], "cached": True})
        if cache_only():                    # replay mode: never a new generation (and no catalogue request either)
            raise CacheMiss(f"PVS_LLM_CACHE_ONLY=1 and this request ({model}, {len(messages)} messages, cache file "
                            f"{path.name}) is not in {CACHE}; no server was called")
        with self._lock:
            self._catalogue(model)
            price_in, price_out = self.prices[model]
            worst = price_in * sum(len(m["content"]) for m in messages) / 2.5 + price_out * max_tokens
            if self.spent_usd + self.reserved_usd + worst > self.budget_usd:
                raise BudgetExceeded(f"spent ${self.spent_usd:.4f} with ${self.reserved_usd:.4f} in flight; this call could "
                                     f"cost up to ${worst:.4f}; budget ${self.budget_usd:.2f} (--budget)")
            self.reserved_usd += worst
        try:
            return self._send(model, request, path, worst, price_in, price_out)
        finally:
            with self._lock:
                self.reserved_usd -= worst

    def _send(self, model, request, path, worst, price_in, price_out):
        cfg = PROVIDERS[self.provider]
        headers = {"Content-Type": "application/json",
                   **({"Authorization": f"Bearer {_api_key(cfg['key'])}"} if cfg["key"] else {})}
        t0 = time.time()
        for attempt in range(self.retries):
            try:
                response = requests.post(_url(self.provider, request["messages"]), headers=headers, json=request, timeout=cfg["timeout_s"])
            except requests.Timeout as e:
                if not cfg["retry_after_timeout"]:
                    raise RuntimeError(f"no reply within {cfg['timeout_s']:.0f} s; not retried, because a timed-out paid "
                                       "request may still be billed") from e
                response = None
            except requests.RequestException:
                response = None
            if response is not None and response.status_code == 200:
                break
            if response is not None and response.status_code in (401, 402, 403):
                raise BillingError(f"HTTP {response.status_code}: {response.text[:200]}")
            if response is not None and response.status_code == 400:
                raise RuntimeError(f"HTTP 400: {response.text[:300]}")
            if attempt == self.retries - 1:
                raise RuntimeError(f"no reply after {self.retries} attempts (last status "
                                   f"{None if response is None else response.status_code}). Is {_url(self.provider, request['messages'])} running?")
            time.sleep(10 * 2 ** attempt + random.random() * 2)
        data = response.json()
        usage = data.get("usage") or {}
        tokens_in, tokens_out = int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
        cost = tokens_in * price_in + tokens_out * price_out
        with self._lock:
            self.spent_usd += cost
            self.calls += 1
        served = data.get("model", "")
        choice = data["choices"][0]
        reply = Reply(text=choice["message"].get("content") or "", model=model, served_model=served,
                      input_tokens=tokens_in, output_tokens=tokens_out, cost_usd=cost, seconds=round(time.time() - t0, 2),
                      cached=False, finish_reason=choice.get("finish_reason"))
        reasoning = choice["message"].get("reasoning") or choice["message"].get("reasoning_content")   # thinking models
        save(path, json.dumps({"request": request, "reply": reply.__dict__, "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                               **({"reasoning": reasoning} if reasoning else {})}))
        if served and served != model:
            raise ServedModelMismatch(f"requested {model}, served {served}")
        return reply


class MockLLM:
    """Offline stand-in: returns whatever `respond(messages)` returns (a text, or (text, finish_reason)), at zero cost."""

    def __init__(self, respond):
        self.respond, self.spent_usd, self.calls = respond, 0.0, 0

    def chat(self, model, messages, **_):
        self.calls += 1
        out = self.respond(messages)
        text, finish = out if isinstance(out, tuple) else (out, "stop")
        return Reply(text=text, model=model, served_model=model, input_tokens=0, output_tokens=0, cost_usd=0.0,
                     seconds=0.0, cached=False, finish_reason=finish)
