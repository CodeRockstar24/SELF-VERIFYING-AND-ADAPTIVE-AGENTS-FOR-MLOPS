import os

from openai import OpenAI

from .base import BaseLLMAdapter, ProviderReply
from .common import get_api_key, ProviderConfigurationError


class LlamaAdapter(BaseLLMAdapter):
    pricing_prefix = "LLAMA"

    def __init__(self):
        api_key = get_api_key("LLAMA_API_KEY")

        self.model = os.getenv(
            "LLAMA_MODEL",
            "llama-3.3-70b-versatile"
        )

        base_url = os.getenv(
            "LLAMA_BASE_URL",
            "https://api.groq.com/openai/v1"
        )

        if not base_url.startswith("https://"):
            raise ProviderConfigurationError(
                "LLAMA_BASE_URL must use HTTPS."
            )

        self.client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=30.0,
            max_retries=0,
        )

    def _complete(
        self,
        instructions: str,
        prompt: str
    ) -> ProviderReply:

        reply = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {
                    "role": "system",
                    "content": instructions,
                },
                {
                    "role": "user",
                    "content": prompt,
                },
            ],
            response_format={"type": "json_object"},
            max_tokens=2048,
        )

        usage = reply.usage
        content = reply.choices[0].message.content

        if not content:
            raise ValueError(
                "Llama returned an empty response"
            )

        if usage is None:
            raise ValueError(
                "Llama did not return token usage metadata"
            )

        return ProviderReply(
            model=reply.model,
            text=content,
            input_tokens=usage.prompt_tokens,
            output_tokens=usage.completion_tokens,
        )
