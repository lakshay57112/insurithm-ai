"""What each model call took: time, tokens and, if prices are set, cost.

Records hold numbers and the step name only, never prompt or letter text. Prices are read from the environment
(`GEMINI_PRICE_IN` and `GEMINI_PRICE_OUT`, in USD per million tokens) because they change; without them the
cost is left empty instead of guessed.
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass
from typing import Any, Iterable

log = logging.getLogger("insurithm.usage")


@dataclass(frozen=True)
class CallUsage:
    stage: str
    seconds: float  # the request that succeeded, without waits between retries
    attempts: int
    prompt_tokens: int
    output_tokens: int  # includes thinking tokens, which are billed as output


def log_call(call: CallUsage) -> None:
    log.info("model call stage=%s seconds=%.2f attempts=%d prompt_tokens=%d output_tokens=%d",
             call.stage, call.seconds, call.attempts, call.prompt_tokens, call.output_tokens)


def from_reply(stage: str, seconds: float, attempts: int, data: dict[str, Any]) -> CallUsage:
    meta = data.get("usageMetadata") or {}
    return CallUsage(stage, seconds, attempts, int(meta.get("promptTokenCount") or 0),
                     int(meta.get("candidatesTokenCount") or 0) + int(meta.get("thoughtsTokenCount") or 0))


def _price(name: str) -> float | None:
    raw = os.environ.get(name, "").strip()
    return float(raw) if raw else None


def cost_usd(prompt_tokens: float, output_tokens: float) -> float | None:
    price_in, price_out = _price("GEMINI_PRICE_IN"), _price("GEMINI_PRICE_OUT")
    if price_in is None or price_out is None:
        return None
    return (prompt_tokens * price_in + output_tokens * price_out) / 1_000_000


class UsageLog:
    """Collects calls. `mark()` before a case and `since(mark)` after it give that case's totals."""

    def __init__(self) -> None:
        self.calls: list[CallUsage] = []

    def add(self, call: CallUsage) -> None:
        self.calls.append(call)

    def mark(self) -> int:
        return len(self.calls)

    def since(self, mark: int) -> dict[str, float]:
        return total(self.calls[mark:])


def total(calls: Iterable[CallUsage]) -> dict[str, float]:
    calls = list(calls)
    return {
        "seconds": round(sum(c.seconds for c in calls), 3),
        "prompt_tokens": sum(c.prompt_tokens for c in calls),
        "output_tokens": sum(c.output_tokens for c in calls),
    }


def percentile(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile: always a value that was really measured."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * q / 100) - 1)]
