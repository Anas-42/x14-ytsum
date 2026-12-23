"""Shared Gemini access: one client, retries with exponential backoff, model fallback,
and token-usage capture for cost reporting. Used by transcription, translation, summary."""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import asdict, dataclass
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from .config import (
    GEMINI_API_VERSION,
    GEMINI_MAX_RPM,
    MAX_SERVER_RETRY_DELAY_S,
    RATE_LIMIT_RETRY_DELAY_S,
    RETRY_ATTEMPTS,
    RETRY_BASE_DELAY_S,
    get_key,
)
from .schema import ErrorCode, PipelineError

log = logging.getLogger(__name__)

TRANSIENT_CODES = {408, 429, 500, 502, 503, 504}


@dataclass
class Usage:
    """Token usage of one successful call (what we would pay for)."""

    model: str
    purpose: str
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    input_modalities: dict | None = None  # e.g. {"VIDEO": 6712, "TEXT": 31}

    def to_dict(self) -> dict:
        return asdict(self)


class AllModelsFailed(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


_client: genai.Client | None = None
_client_lock = threading.Lock()


def client() -> genai.Client:
    """Process-wide singleton. The lock matters: parallel windows used to race here, creating
    two clients; the discarded one's destructor closed the shared HTTP connection
    ("Cannot send a request, as the client has been closed")."""
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                key = get_key("GEMINI_API_KEY")
                if not key:
                    raise PipelineError(ErrorCode.CONFIG_ERROR, "GEMINI_API_KEY is not set (see .env.example).")
                _client = genai.Client(api_key=key, http_options=types.HttpOptions(api_version=GEMINI_API_VERSION))
    return _client


class _RateLimiter:
    """Minimum spacing between request starts (thread-safe). Simple and predictable:
    with GEMINI_MAX_RPM=10, requests start at most every 6 s across all threads."""

    def __init__(self, rpm: int):
        self.interval = 60.0 / rpm if rpm > 0 else 0.0
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next)
            self._next = start + self.interval
        if start > now:
            time.sleep(start - now)


_limiter = _RateLimiter(GEMINI_MAX_RPM)

# Circuit breaker: models whose DAILY quota is exhausted are skipped for the rest of the
# process (retrying a daily limit is pointless; real case: free tier = 20 requests/day/model).
_exhausted: set[str] = set()
_exhausted_lock = threading.Lock()


def _is_daily_quota(e: genai_errors.APIError) -> bool:
    try:
        for d in (e.details or {}).get("error", {}).get("details", []):
            for v in d.get("violations", []) or []:
                if "PerDay" in v.get("quotaId", ""):
                    return True
    except (AttributeError, TypeError):
        pass
    hint = _server_retry_delay(e)
    return hint is not None and hint > MAX_SERVER_RETRY_DELAY_S


def reset_circuit_breaker() -> None:
    with _exhausted_lock:
        _exhausted.clear()


def _server_retry_delay(e: genai_errors.APIError) -> float | None:
    """Extract google.rpc.RetryInfo.retryDelay (e.g. '37s') from an error, if present."""
    try:
        for d in (e.details or {}).get("error", {}).get("details", []):
            if d.get("@type", "").endswith("RetryInfo") and d.get("retryDelay"):
                return float(str(d["retryDelay"]).rstrip("s"))
    except (AttributeError, TypeError, ValueError):
        pass
    return None


def _usage(resp, model: str, purpose: str) -> Usage:
    u = resp.usage_metadata
    if u is None:
        return Usage(model=model, purpose=purpose)
    return Usage(
        model=model,
        purpose=purpose,
        input_tokens=u.prompt_token_count or 0,
        output_tokens=u.candidates_token_count or 0,
        thinking_tokens=u.thoughts_token_count or 0,
        input_modalities={d.modality.name: d.token_count for d in (u.prompt_tokens_details or [])} or None,
    )


def generate_json(
    models: list[str],
    contents,
    schema: dict,
    purpose: str,
    thinking: types.ThinkingLevel = types.ThinkingLevel.LOW,
    extra_config: dict | None = None,
) -> tuple[dict, Usage]:
    """Call Gemini with a JSON schema. Retries transient errors with backoff, then falls back
    to the next model. Returns (parsed_json, usage). Raises AllModelsFailed."""
    errors: list[str] = []
    for model in models:
        if model in _exhausted:
            errors.append(f"{model}: skipped (daily quota exhausted earlier)")
            continue
        level = thinking
        attempt = 0
        while attempt < RETRY_ATTEMPTS:
            attempt += 1
            try:
                _limiter.wait()
                resp = client().models.generate_content(
                    model=model,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_json_schema=schema,
                        thinking_config=types.ThinkingConfig(thinking_level=level),
                        temperature=0.0 if purpose.startswith("transcribe") else None,
                        **(extra_config or {}),
                    ),
                )
                text = resp.text
                if not text:
                    reason = getattr(resp.candidates[0], "finish_reason", None) if resp.candidates else None
                    raise ValueError(f"empty response (finish_reason={reason})")
                return json.loads(text), _usage(resp, model, purpose)
            except genai_errors.APIError as e:
                code = getattr(e, "code", None)
                text = str(getattr(e, "message", e))
                msg = f"{model}: HTTP {code} {text[:120]}"
                # Model doesn't support the requested thinking level → retry once at LOW.
                if code == 400 and "thinking level" in text.lower() and level != types.ThinkingLevel.LOW:
                    log.warning("%s — retrying with thinking level LOW", msg)
                    level = types.ThinkingLevel.LOW
                    attempt -= 1
                    continue
                if code == 429 and _is_daily_quota(e):
                    with _exhausted_lock:
                        _exhausted.add(model)
                    log.warning("%s — DAILY quota exhausted; skipping this model from now on", msg)
                    errors.append(f"{model}: daily quota exhausted")
                    break
                if code in TRANSIENT_CODES and attempt < RETRY_ATTEMPTS:
                    hint = _server_retry_delay(e)
                    if hint is not None:
                        delay = min(hint + 1, MAX_SERVER_RETRY_DELAY_S)
                    elif code == 429:
                        delay = RATE_LIMIT_RETRY_DELAY_S * attempt
                    else:
                        delay = RETRY_BASE_DELAY_S * 2 ** (attempt - 1)
                    log.warning("%s — retrying in %.0fs (attempt %d/%d)", msg, delay, attempt, RETRY_ATTEMPTS)
                    time.sleep(delay)
                    continue
                errors.append(msg)
                break  # non-transient or out of retries → next model
            except (ValueError, json.JSONDecodeError) as e:
                # Malformed/empty output: retry once on same model, then move on.
                msg = f"{model}: bad output ({str(e)[:120]})"
                if attempt < 2:
                    log.warning("%s — retrying", msg)
                    continue
                errors.append(msg)
                break
            except PipelineError:
                raise
            except Exception as e:  # network/SDK errors: retry with backoff, then next model
                msg = f"{model}: {type(e).__name__}: {str(e)[:120]}"
                if attempt < RETRY_ATTEMPTS:
                    log.warning("%s — retrying", msg)
                    time.sleep(RETRY_BASE_DELAY_S * 2 ** (attempt - 1))
                    continue
                errors.append(msg)
                break
    raise AllModelsFailed(errors)


# ---------- provider-agnostic text generation (Gemini or Groq) ----------


def _groq_json(model: str, system: str, user: str, schema: dict, purpose: str) -> tuple[dict, Usage]:
    from groq import Groq

    key = get_key("GROQ_API_KEY")
    if not key:
        raise AllModelsFailed([f"groq:{model}: GROQ_API_KEY not set"])
    _limiter.wait()
    try:
        resp = Groq(api_key=key, max_retries=2).chat.completions.create(  # SDK retries 429/5xx, honours retry-after
            model=model,
            messages=[
                {"role": "system", "content": system + "\n\nRespond ONLY with a JSON object matching this JSON schema:\n" + json.dumps(schema)},
                {"role": "user", "content": user},
            ],
            response_format={"type": "json_object"},
            temperature=0.2,
        )
        data = json.loads(resp.choices[0].message.content or "")
    except Exception as e:
        raise AllModelsFailed([f"groq:{model}: {type(e).__name__}: {str(e)[:150]}"]) from e
    u = resp.usage
    return data, Usage(model=f"groq:{model}", purpose=purpose, input_tokens=u.prompt_tokens or 0, output_tokens=u.completion_tokens or 0)


def generate_text_json(specs: list[str], system: str, user: str, schema: dict, purpose: str) -> tuple[dict, Usage]:
    """Try 'provider:model' specs in order (e.g. 'gemini:gemini-3.6-flash', 'groq:openai/gpt-oss-120b')."""
    errors: list[str] = []
    for spec in specs:
        provider, _, model = spec.partition(":")
        try:
            if provider == "gemini":
                return generate_json(
                    [model], user, schema, purpose, thinking=types.ThinkingLevel.LOW,
                    extra_config={"system_instruction": system},
                )
            if provider == "groq":
                return _groq_json(model, system, user, schema, purpose)
            errors.append(f"{spec}: unknown provider")
        except AllModelsFailed as e:
            errors.extend(e.errors)
    raise AllModelsFailed(errors)
