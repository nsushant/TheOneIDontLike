"""Bounded in-process replay and per-request provider accounting."""
from collections import OrderedDict
from hashlib import sha256
from threading import Lock
from time import monotonic


_responses: OrderedDict[bytes, tuple[float, str]] = OrderedDict()
_cache_lock = Lock()


def response_key(model: str, api_key: str, payload: bytes) -> bytes:
    return sha256(model.encode() + b"\0" + sha256(api_key.encode()).digest() + payload).digest()


def cached_response(key: bytes) -> str | None:
    with _cache_lock:
        entry = _responses.pop(key, None)
        if entry and monotonic() - entry[0] < 3600:
            _responses[key] = entry
            return entry[1]
    return None


def remember_response(key: bytes, response: str) -> None:
    if len(response.encode()) > 32_768:
        return
    with _cache_lock:
        _responses[key] = (monotonic(), response)
        _responses.move_to_end(key)
        if len(_responses) > 256:
            _responses.popitem(last=False)


class ModelUsage:
    def __init__(self, *, call_limit: int, output_limit: int):
        self.call_limit = call_limit
        self.output_limit = output_limit
        self.reserved_output = 0
        self.stages: dict[str, dict[str, int]] = {}
        self.lock = Lock()
        self.failure = None

    def _stage(self, stage: str) -> dict[str, int]:
        return self.stages.setdefault(stage, {
            "calls": 0, "cache_hits": 0, "input_tokens": 0, "output_tokens": 0,
        })

    def reserve(self, stage: str, output_cap: int) -> bool:
        with self.lock:
            if self.failure or sum(row["calls"] for row in self.stages.values()) >= self.call_limit:
                return False
            if self.reserved_output + output_cap > self.output_limit:
                return False
            self.reserved_output += output_cap
            self._stage(stage)["calls"] += 1
            return True

    def record(self, stage: str, *, input_tokens=0, output_tokens=0, cache_hit=False) -> None:
        with self.lock:
            row = self._stage(stage)
            row["input_tokens"] += input_tokens
            row["output_tokens"] += output_tokens
            row["cache_hits"] += int(cache_hit)

    def fail(self, error: Exception) -> None:
        with self.lock:
            if self.failure is None:
                self.failure = error

    def summary(self) -> dict:
        with self.lock:
            return {"call_limit": self.call_limit, "output_token_limit": self.output_limit,
                    "stages": {stage: dict(row) for stage, row in self.stages.items()}}
