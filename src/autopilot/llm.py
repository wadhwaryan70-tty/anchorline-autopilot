"""Gemini over REST. The model only judges; it has no tools. Retries: 4 attempts, waits 5/20/60 s, 60 s timeout.
The fallback model is used only when the main one cannot be reached, never on invalid output."""
from __future__ import annotations
import hashlib, json, os, time
import httpx
from . import config, log

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class LLMUnavailable(RuntimeError):
    pass


def prompt(name: str) -> tuple[str, str, str]:
    """Return (text, version, sha256[:12]) of the newest prompts/<name>-vN.md."""
    files = sorted(config.ROOT.joinpath("prompts").glob(f"{name}-v*.md"))
    p = files[-1]
    t = p.read_text()
    return t, p.stem, hashlib.sha256(t.encode()).hexdigest()[:12]


def _call(model: str, system: str, user: str, schema: dict | None, timeout: float) -> tuple[str, dict]:
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise LLMUnavailable("GEMINI_API_KEY missing")
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json",
                             "thinkingConfig": {"thinkingLevel": "low"}},
    }
    if schema:
        body["generationConfig"]["responseSchema"] = schema
    r = httpx.post(API.format(model=model), json=body, timeout=httpx.Timeout(timeout, connect=10.0),
                   headers={"x-goog-api-key": key, "Connection": "close"})
    if r.status_code in (429, 500, 502, 503, 504):
        raise httpx.HTTPStatusError(str(r.status_code), request=r.request, response=r)
    r.raise_for_status()
    d = r.json()
    text = d["candidates"][0]["content"]["parts"][0]["text"]
    return text, d.get("usageMetadata", {})


def generate_json(job: str, run_id: str, prompt_name: str, user: str, schema: dict | None, validate) -> object:
    """Call with retries and fallback; validate(parsed) must return the typed object or raise.
    Invalid output: one re-ask on the same model, then fail (no fallback for invalid output)."""
    cfg = config.pilot()["llm"]
    system, version, phash = prompt(prompt_name)
    waits = cfg["retry_waits_s"]
    for model in (cfg["model"], cfg["fallback_model"]):
        reached = False
        for attempt in range(len(waits) + 1):
            try:
                t0 = time.time()
                text, usage = _call(model, system, user, schema, cfg["timeout_s"])
                reached = True
                log.append("llm_calls", {"run_id": run_id, "job": job, "model": model, "prompt": version, "prompt_hash": phash,
                                         "in_tokens": usage.get("promptTokenCount", 0),
                                         "out_tokens": usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0),
                                         "latency_s": round(time.time() - t0, 1)})
                try:
                    return validate(json.loads(text))
                except Exception as e:  # noqa: BLE001
                    log.error(run_id, "llm_invalid", f"{model}: {type(e).__name__}: {e}")
                    if attempt >= 1:
                        raise ValueError("invalid LLM output after re-ask") from e
                    continue
            except (httpx.HTTPError, KeyError, IndexError) as e:
                log.error(run_id, "llm_unreachable", f"{model} attempt {attempt + 1}: {type(e).__name__}")
                if attempt < len(waits):
                    time.sleep(waits[attempt])
        if reached:
            break
    raise LLMUnavailable("model unavailable after retries and fallback")
