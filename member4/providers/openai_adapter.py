import os

from openai import OpenAI

from .base import BaseLLMAdapter, ProviderReply
from .common import get_api_key


class OpenAIAdapter(BaseLLMAdapter):
    pricing_prefix = "OPENAI"

    def __init__(self):
        api_key = get_api_key("OPENAI_API_KEY")
        self.model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
        self.client = OpenAI(
            api_key=api_key,
            timeout=30.0,
            max_retries=0,
            default_headers={"Accept-Encoding": "gzip"},
        )

    def _complete(self, instructions: str, prompt: str) -> ProviderReply:
        reply = self.client.responses.create(
            model=self.model,
            instructions=instructions,
            input=prompt,
            max_output_tokens=500,
        )
        usage = reply.usage
        return ProviderReply(
            reply.model, reply.output_text,
            usage.input_tokens if usage else 0,
            usage.output_tokens if usage else 0,
        )
