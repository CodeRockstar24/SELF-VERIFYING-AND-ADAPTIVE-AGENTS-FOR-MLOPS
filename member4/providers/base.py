
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from time import perf_counter
from typing import Any

from .common import SYSTEM_PROMPT, build_prompt, estimate_cost, parse_response


@dataclass
class LLMResponse:
    model: str
    content: dict[str, Any]
    latency_ms: float
    input_tokens: int
    output_tokens: int
    estimated_cost_usd: float | None


@dataclass(frozen=True)
class ProviderReply:
    model: str
    text: str
    input_tokens: int
    output_tokens: int


class BaseLLMAdapter(ABC):
    pricing_prefix: str

    def analyze(
        self,
        incident: dict[str, Any],
        *,
        instructions: str = SYSTEM_PROMPT,
        parse: Callable[[str], dict[str, Any]] = parse_response,
    ) -> LLMResponse:
        start = perf_counter()
        prompt = build_prompt(incident)
        input_tokens = output_tokens = 0
        for attempt in range(2):
            reply = self._complete(instructions, prompt)
            input_tokens += reply.input_tokens
            output_tokens += reply.output_tokens
            try:
                content = parse(reply.text)
            except ValueError:
                if attempt:
                    raise
            else:
                return LLMResponse(
                    model=reply.model,
                    content=content,
                    latency_ms=(perf_counter() - start) * 1000,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    estimated_cost_usd=estimate_cost(
                        input_tokens, output_tokens, self.pricing_prefix
                    ),
                )
        raise AssertionError("Response validation loop exhausted")

    @abstractmethod
    def _complete(self, instructions: str, prompt: str) -> ProviderReply:
        """Make a single provider request without tools."""
