"""Recorded and opt-in HTTP adapters for GPT, Claude, Gemini, and local Llama."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol

import httpx


@dataclass(frozen=True)
class ProviderResponse:
    provider_id: str
    model_id: str
    text: str
    latency_seconds: float
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    recorded: bool = False


class LLMProvider(Protocol):
    @property
    def provider_id(self) -> str: ...

    @property
    def model_id(self) -> str: ...

    def complete(self, prompt: str) -> ProviderResponse: ...


@dataclass(frozen=True)
class RecordedProvider:
    """Offline provider for reproducible tests; never represents a live API call."""

    provider_id: str
    model_id: str
    response_text: str

    def complete(self, prompt: str) -> ProviderResponse:
        if not prompt.strip():
            raise ValueError("Prompt cannot be empty")
        return ProviderResponse(
            provider_id=self.provider_id,
            model_id=self.model_id,
            text=self.response_text,
            latency_seconds=0.0,
            recorded=True,
        )


@dataclass(frozen=True)
class OpenAIProvider:
    api_key: str
    model_id: str
    provider_id: str = "openai"
    timeout_seconds: float = 30.0
    endpoint: str = "https://api.openai.com/v1/responses"

    def complete(self, prompt: str) -> ProviderResponse:
        started = time.perf_counter()
        with httpx.Client(timeout=self.timeout_seconds) as client:
            response = client.post(
                self.endpoint,
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model_id, "input": prompt, "max_output_tokens": 1200},
            )
            response.raise_for_status()
            body = response.json()
        text = body.get("output_text") or _openai_output_text(body)
        usage = body.get("usage", {})
        return ProviderResponse(
            self.provider_id,
            self.model_id,
            text,
            time.perf_counter() - started,
            int(usage.get("input_tokens", 0)),
            int(usage.get("output_tokens", 0)),
        )


@dataclass(frozen=True)
class AnthropicProvider:
    api_key: str
    model_id: str
    provider_id: str = "anthropic"
    timeout_seconds: float = 30.0
    endpoint: str = "https://api.anthropic.com/v1/messages"

    def complete(self, prompt: str) -> ProviderResponse:
        started = time.perf_counter()
        with httpx.Client(timeout=self.timeout_seconds) as client:
            response = client.post(
                self.endpoint,
                headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
                json={
                    "model": self.model_id,
                    "max_tokens": 1200,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            response.raise_for_status()
            body = response.json()
        content = body.get("content", [])
        text = "".join(str(item.get("text", "")) for item in content if item.get("type") == "text")
        usage = body.get("usage", {})
        return ProviderResponse(
            self.provider_id,
            self.model_id,
            text,
            time.perf_counter() - started,
            int(usage.get("input_tokens", 0)),
            int(usage.get("output_tokens", 0)),
        )


@dataclass(frozen=True)
class GeminiProvider:
    api_key: str
    model_id: str
    provider_id: str = "gemini"
    timeout_seconds: float = 30.0
    endpoint_root: str = "https://generativelanguage.googleapis.com/v1beta/models"

    def complete(self, prompt: str) -> ProviderResponse:
        started = time.perf_counter()
        endpoint = f"{self.endpoint_root}/{self.model_id}:generateContent"
        with httpx.Client(timeout=self.timeout_seconds) as client:
            response = client.post(
                endpoint,
                headers={"x-goog-api-key": self.api_key},
                json={
                    "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json"},
                },
            )
            response.raise_for_status()
            body = response.json()
        parts = body["candidates"][0]["content"]["parts"]
        text = "".join(str(item.get("text", "")) for item in parts)
        usage = body.get("usageMetadata", {})
        return ProviderResponse(
            self.provider_id,
            self.model_id,
            text,
            time.perf_counter() - started,
            int(usage.get("promptTokenCount", 0)),
            int(usage.get("candidatesTokenCount", 0)),
        )


@dataclass(frozen=True)
class OllamaProvider:
    """Local Ollama adapter for a Llama model; no cloud key or GPU is required."""

    model_id: str
    provider_id: str = "llama-local"
    timeout_seconds: float = 120.0
    endpoint: str = "http://127.0.0.1:11434/api/chat"

    def complete(self, prompt: str) -> ProviderResponse:
        started = time.perf_counter()
        with httpx.Client(timeout=self.timeout_seconds) as client:
            response = client.post(
                self.endpoint,
                json={
                    "model": self.model_id,
                    "messages": [{"role": "user", "content": prompt}],
                    "format": "json",
                    "stream": False,
                },
            )
            response.raise_for_status()
            body = response.json()
        return ProviderResponse(
            self.provider_id,
            self.model_id,
            str(body["message"]["content"]),
            time.perf_counter() - started,
            int(body.get("prompt_eval_count", 0)),
            int(body.get("eval_count", 0)),
        )


def _openai_output_text(body: dict[str, object]) -> str:
    fragments: list[str] = []
    output = body.get("output")
    if not isinstance(output, list):
        return ""
    for item in output:
        if not isinstance(item, dict):
            continue
        for content in item.get("content", []):
            if isinstance(content, dict) and content.get("type") == "output_text":
                fragments.append(str(content.get("text", "")))
    return "".join(fragments)
