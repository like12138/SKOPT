"""LLM boundary with provider usage accounting and an offline scripted backend."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from typing import Any, Protocol, Sequence
from urllib.request import Request, urlopen
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None

    @classmethod
    def from_mapping(cls, value: dict[str, Any] | None) -> "TokenUsage":
        value = value or {}
        return cls(value.get("input_tokens"), value.get("output_tokens"), value.get("total_tokens"))


@dataclass(frozen=True)
class LLMResponse:
    content: str
    usage: TokenUsage
    response_id: str | None = None


class LLMBackend(Protocol):
    def complete(self, prompt: str, *, json_mode: bool, temperature: float) -> LLMResponse:
        ...


@dataclass(frozen=True)
class LLMCallRecord:
    call_index: int
    method: str
    phase: str
    operator: str | None
    prompt: str
    response: str
    usage: TokenUsage
    response_id: str | None


class LLMCallLedger:
    def __init__(self, backend: LLMBackend, *, method: str, request_namespace: str | None = None):
        self.backend = backend
        self.method = method
        self.request_namespace = request_namespace
        self.calls: list[LLMCallRecord] = []

    def complete(self, prompt: str, *, phase: str, operator: str | None = None, json_mode: bool = True, temperature: float = 0.0) -> LLMResponse:
        if self.request_namespace is not None:
            prompt = (
                f"{prompt}\nrequest_id: "
                f"{self.request_namespace}:{len(self.calls) + 1}"
            )
        response = self.backend.complete(prompt, json_mode=json_mode, temperature=temperature)
        self.calls.append(LLMCallRecord(
            len(self.calls) + 1, self.method, phase, operator, prompt, response.content,
            response.usage, response.response_id,
        ))
        return response

    def usage_between(self, first_call: int, last_call: int | None = None) -> dict[str, int | None]:
        selected = self.calls[first_call:last_call]
        def total(field: str) -> int | None:
            values = [getattr(record.usage, field) for record in selected]
            return None if any(value is None for value in values) else sum(int(value) for value in values)
        return {
            "input_tokens": total("input_tokens"),
            "output_tokens": total("output_tokens"),
            "total_tokens": total("total_tokens"),
        }

    def to_dict(self) -> list[dict[str, Any]]:
        return [asdict(record) for record in self.calls]

    def summary(self) -> dict[str, int | None]:
        usage = self.usage_between(0)
        return {"calls": len(self.calls), **usage}


class ScriptedLLMBackend:
    """Deterministic test backend; it never performs network calls."""

    def __init__(self, responses: Sequence[str | dict[str, Any]]):
        self._responses = list(responses)
        self._cursor = 0

    def complete(self, prompt: str, *, json_mode: bool, temperature: float) -> LLMResponse:
        if self._cursor >= len(self._responses):
            raise RuntimeError("scripted LLM responses exhausted")
        raw = self._responses[self._cursor]
        self._cursor += 1
        content = json.dumps(raw) if isinstance(raw, dict) else str(raw)
        return LLMResponse(content, TokenUsage(None, None, None))


class OpenAICompatibleBackend:
    def __init__(self, *, endpoint, api_key, model, timeout=300):
        if not endpoint or not api_key or not model:
            raise ValueError("Set SKOPT_API_ENDPOINT, SKOPT_API_KEY and SKOPT_MODEL")
        endpoint = endpoint.strip().rstrip("/")
        if "://" not in endpoint:
            endpoint = "https://" + endpoint
        parts = urlsplit(endpoint)
        if parts.scheme not in {"http", "https"} or not parts.netloc or parts.username or parts.password:
            raise ValueError("Invalid API endpoint; supply credentials through the key environment variable")
        if not endpoint.endswith("/chat/completions"):
            endpoint += "/chat/completions" if endpoint.endswith("/v1") else "/v1/chat/completions"
        self.endpoint, self.api_key, self.model, self.timeout = endpoint, api_key, model, timeout

    def complete(self, prompt, *, json_mode=True, temperature=0.0):
        payload = dict(model=self.model, temperature=temperature,
                       messages=[{"role": "user", "content": prompt}])
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        request = Request(self.endpoint, data=json.dumps(payload).encode("utf-8"),
                          headers={"Authorization": "Bearer " + self.api_key, "Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = json.loads(response.read())
            content = raw["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ValueError("LLM response content must be text")
            usage = raw.get("usage") or {}
            return LLMResponse(content, TokenUsage(usage.get("prompt_tokens"),
                               usage.get("completion_tokens"), usage.get("total_tokens")), raw.get("id"))
        except HTTPError as exc:
            # Do not persist provider bodies that could contain credentials.
            raise RuntimeError(f"LLM HTTP error {exc.code}") from None
        except (URLError, TimeoutError):
            raise RuntimeError("LLM connection failed or request timed out") from None
        except (KeyError, IndexError, TypeError, ValueError):
            raise RuntimeError("Invalid LLM response structure") from None
