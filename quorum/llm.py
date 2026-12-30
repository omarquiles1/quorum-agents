"""Small OpenAI-compatible client with a call budget, bounded retries and schema validation."""
from __future__ import annotations

import asyncio
import json
import os
import random
from typing import Protocol

import httpx
from pydantic import BaseModel, ValidationError

# Endpoints are fixed on purpose: a visitor chooses a name, never a URL.
PROVIDERS = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY",
               ["gemini-3-flash-preview", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"], "max_tokens"),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY",
               ["gpt-6.1-terra", "gpt-6-luna"], "max_completion_tokens"),
    "deepseek": ("https://api.deepseek.com", "DEEPSEEK_API_KEY",
                 ["deepseek-v4-pro", "deepseek-flash"], "max_tokens"),
}


ATTEMPT_TIMEOUT = 25.0


class AgentError(Exception):
    """An error that is safe to show to the user."""


class Budget:
    def __init__(self, max_calls: int) -> None:
        self.max_calls, self.used = max_calls, 0

    def spend(self) -> None:
        if self.used >= self.max_calls:
            raise AgentError(f"Call budget exhausted ({self.max_calls}).")
        self.used += 1


class LLM(Protocol):
    async def complete(self, slot: int, system: str, user: str) -> str: ...
    def model_name(self, slot: int) -> str: ...


class HttpLLM:
    """`slot` spreads the agents across every available model. A model that stalls is dropped for the rest
    of the review and its work moves to the next one, so one overloaded model cannot block the result."""

    def __init__(self, keys: dict[str, str], budget: Budget, client: httpx.AsyncClient) -> None:
        available = [n for n in PROVIDERS if keys.get(n)]
        if not available:
            raise AgentError("No API key. Add one in the form or in .env.")
        depth = max(len(PROVIDERS[n][2]) for n in available)
        self.route = [(n, PROVIDERS[n][2][i]) for i in range(depth) for n in available if i < len(PROVIDERS[n][2])]
        self.down: set[tuple[str, str]] = set()
        self.keys, self.budget, self.client = keys, budget, client
        self.gate = asyncio.Semaphore(3)

    def _candidates(self, slot: int) -> list[tuple[str, str]]:
        start = slot % len(self.route)
        return [r for r in self.route[start:] + self.route[:start] if r not in self.down]

    def model_name(self, slot: int) -> str:
        return "/".join((self._candidates(slot) or self.route)[0])

    async def complete(self, slot: int, system: str, user: str) -> str:
        async with self.gate:
            while options := self._candidates(slot):
                answer = await self._try(options[0], system, user)
                if answer is not None:
                    return answer
                self.down.add(options[0])
        raise AgentError("Every model is unavailable or rate limited. Try again in a minute.")

    async def _try(self, target: tuple[str, str], system: str, user: str) -> str | None:
        """Return the answer, or None if this model should be skipped. Bad keys and bad requests raise."""
        provider, model = target
        url, _, _, limit_name = PROVIDERS[provider]
        body = {"model": model, limit_name: 6000, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        for attempt in range(2):
            self.budget.spend()
            try:
                response = await self.client.post(f"{url}/chat/completions", json=body, timeout=ATTEMPT_TIMEOUT,
                                                  headers={"Authorization": f"Bearer {self.keys[provider]}"})
            except httpx.TimeoutException:
                return None  # a stalled model rarely recovers within the same review
            except httpx.HTTPError:
                response = None
            if response is not None:
                if response.status_code == 200:
                    try:
                        return response.json()["choices"][0]["message"]["content"] or ""
                    except (ValueError, KeyError, IndexError, TypeError) as e:
                        raise AgentError(f"{provider} returned an unexpected response.") from e
                if response.status_code in (401, 403):
                    raise AgentError(f"{provider} rejected the API key.")
                if response.status_code == 404:
                    return None  # model retired or not open to this account
                if response.status_code != 429 and response.status_code < 500:
                    raise AgentError(f"{provider} rejected the request (HTTP {response.status_code}).")
            if attempt == 0:
                await asyncio.sleep(2 + random.random())
        return None


def parse[T: BaseModel](raw: str, schema: type[T]) -> T:
    text = raw.strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in the answer")
    return schema.model_validate(json.loads(text[start:end + 1]))


async def ask[T: BaseModel](llm: LLM, slot: int, system: str, user: str, schema: type[T]) -> T:
    """Ask, validate, and give the model exactly one chance to fix malformed output."""
    raw = await llm.complete(slot, system, user)
    try:
        return parse(raw, schema)
    except (ValueError, ValidationError) as e:
        problem = str(e)[:500]
    retry = f"{user}\n\nYour previous answer was invalid: {problem}\nReturn only the corrected JSON object."
    try:
        return parse(await llm.complete(slot, system, retry), schema)
    except (ValueError, ValidationError) as e:
        raise AgentError("The model did not return valid structured output twice in a row.") from e


def server_keys() -> dict[str, str]:
    if os.environ.get("QUORUM_PUBLIC") == "1" or os.environ.get("VERCEL"):
        return {}
    return {name: key for name, p in PROVIDERS.items() if (key := os.environ.get(p[1], "").strip())}
