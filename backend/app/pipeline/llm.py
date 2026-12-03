"""Thin Claude layer: image packing, structured calls, cost and latency accounting."""
from __future__ import annotations

import base64
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, TypeVar

import anthropic
import cv2
import numpy as np
from pydantic import BaseModel

from .. import config

T = TypeVar("T", bound=BaseModel)

_client: anthropic.Anthropic | None = None
_client_lock = threading.Lock()


def client() -> anthropic.Anthropic:
    global _client
    with _client_lock:
        if _client is None:
            _client = anthropic.Anthropic(max_retries=4, timeout=180.0)
    return _client


class ServiceUnavailable(RuntimeError):
    """The model service refused every request (no credit, bad key, account disabled)."""


def _fatal_reason(e: Exception) -> str | None:
    msg = str(e).lower()
    if isinstance(e, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return "The Claude API key was rejected. Check ANTHROPIC_API_KEY on the server."
    if isinstance(e, anthropic.BadRequestError) and ("credit balance" in msg or "billing" in msg):
        return "The Claude API account has run out of credit, so the AI review could not run. Top up the account and upload again."
    return None


def preflight() -> None:
    """One tiny request before the model stages, so a dead key or empty account fails fast and clearly."""
    try:
        client().messages.create(model=config.MODEL_FAST, max_tokens=1,
                                 messages=[{"role": "user", "content": "ok"}])
    except Exception as e:  # noqa: BLE001
        reason = _fatal_reason(e)
        if reason:
            raise ServiceUnavailable(reason) from e


@dataclass
class Ledger:
    """Per-review token/cost/latency accounting, shown in the UI and the eval report."""
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cost_usd: float = 0.0
    by_stage: dict[str, dict[str, float]] = field(default_factory=dict)
    failures: int = 0
    fatal: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, stage: str, model: str, usage: Any, seconds: float) -> None:
        pin, pout, pcache = config.PRICING.get(model, (4.0, 20.0, 0.2))
        inp = getattr(usage, "input_tokens", 0) or 0
        out = getattr(usage, "output_tokens", 0) or 0
        cr = getattr(usage, "cache_read_input_tokens", 0) or 0
        cw = getattr(usage, "cache_creation_input_tokens", 0) or 0
        if model == "claude-haiku-5-5" and inp + cr + cw > 100_000:
            pin, pout = 0.50, 2.50
        cost = (inp * pin + cw * pin * 1.25 + cr * pcache + out * pout) / 1e6
        with self._lock:
            self.calls += 1
            self.input_tokens += inp + cr + cw
            self.output_tokens += out
            self.cache_read += cr
            self.cost_usd += cost
            st = self.by_stage.setdefault(stage, {"calls": 0, "cost_usd": 0.0, "seconds": 0.0})
            st["calls"] += 1
            st["cost_usd"] += cost
            st["seconds"] = max(st["seconds"], seconds)

    def to_dict(self) -> dict:
        return {"calls": self.calls, "input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                "cache_read_tokens": self.cache_read, "cost_usd": round(self.cost_usd, 4),
                "failures": self.failures,
                "by_stage": {k: {"calls": int(v["calls"]), "cost_usd": round(v["cost_usd"], 4)}
                             for k, v in self.by_stage.items()}}


# ---------------------------------------------------------------- images ----

def encode(img: np.ndarray, max_side: int = 1568, quality: int = 88) -> str:
    """RGB ndarray -> base64 JPEG, downscaled so the long edge <= max_side."""
    h, w = img.shape[:2]
    s = min(1.0, max_side / max(h, w))
    if s < 1.0:
        img = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(img, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("JPEG encode failed")
    return base64.standard_b64encode(buf.tobytes()).decode()


def image_block(img: np.ndarray, max_side: int = 1568) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": encode(img, max_side)}}


def text_block(text: str) -> dict:
    return {"type": "text", "text": text}


def labelled(label: str, img: np.ndarray, max_side: int = 1568) -> list[dict]:
    """A caption immediately followed by its image; captions carry ids and timecodes."""
    return [text_block(label), image_block(img, max_side)]


# ----------------------------------------------------------------- calls ----

def call_structured(
    *,
    stage: str,
    model: str,
    system: str,
    content: list[dict],
    schema: type[T],
    ledger: Ledger,
    effort: str = "medium",
    max_tokens: int = 16000,
) -> T | None:
    """One structured Claude call. Returns None (and records a failure) instead of raising,
    so one bad call never sinks a whole review."""
    t0 = time.time()
    key = _cache_key(model, system, content, schema, effort) if CACHE_DIR else None
    if key and (hit := _cache_get(key, schema)) is not None:
        return hit
    try:
        kwargs: dict[str, Any] = dict(
            model=model,
            max_tokens=max_tokens,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": content}],
            output_format=schema,
            output_config={"effort": effort},
        )
        resp = client().messages.parse(**kwargs)
        ledger.add(stage, model, resp.usage, time.time() - t0)
        if resp.stop_reason == "refusal":
            ledger.failures += 1
            return None
        if key and resp.parsed_output is not None:
            _cache_put(key, resp.parsed_output)
        return resp.parsed_output
    except (anthropic.APIStatusError, anthropic.APIConnectionError, ValueError, json.JSONDecodeError) as e:
        ledger.failures += 1
        ledger.fatal = ledger.fatal or _fatal_reason(e)
        print(f"[llm] {stage} failed: {type(e).__name__}: {str(e)[:300]}")
        return None
    except Exception as e:  # pydantic validation and anything unexpected
        ledger.failures += 1
        print(f"[llm] {stage} failed: {type(e).__name__}: {str(e)[:300]}")
        return None


# ------------------------------------------------------------ dev cache ----
# Set LLM_CACHE_DIR to replay identical requests from disk while iterating on later
# stages (eval runs). Off in production.
import hashlib
import os
from pathlib import Path

CACHE_DIR = Path(os.environ["LLM_CACHE_DIR"]) if os.getenv("LLM_CACHE_DIR") else None


def _cache_key(model, system, content, schema, effort) -> str:
    h = hashlib.sha256()
    h.update(json.dumps([model, system, effort, schema.__name__, json.dumps(schema.model_json_schema(), sort_keys=True)]).encode())
    h.update(json.dumps(content, sort_keys=True).encode())
    return h.hexdigest()[:32]


def _cache_get(key, schema):
    p = CACHE_DIR / f"{key}.json"
    if p.exists():
        try:
            return schema.model_validate_json(p.read_text())
        except Exception:
            return None
    return None


def _cache_put(key, obj) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    (CACHE_DIR / f"{key}.json").write_text(obj.model_dump_json())


def pmap(fn: Callable[[Any], Any], items: Iterable[Any], workers: int | None = None) -> list[Any]:
    items = list(items)
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=min(workers or config.LLM_CONCURRENCY, len(items))) as ex:
        return list(ex.map(fn, items))


def available() -> bool:
    import os
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))
