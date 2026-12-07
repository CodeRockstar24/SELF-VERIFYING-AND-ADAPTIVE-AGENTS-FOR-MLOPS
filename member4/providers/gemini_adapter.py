import os

from google import genai
from google.genai import types

from .base import BaseLLMAdapter, ProviderReply
from .common import get_api_key


class GeminiAdapter(BaseLLMAdapter):
    pricing_prefix = "GEMINI"

    def __init__(self):
        api_key = get_api_key("GEMINI_API_KEY")

        self.model = os.getenv(
            "GEMINI_MODEL",
            "gemini-2.5-flash"
        )

        self.client = genai.Client(
            api_key=api_key
        )

    def _complete(
        self,
        instructions: str,
        prompt: str
    ) -> ProviderReply:

        reply = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=instructions,
                response_mime_type="application/json",
                max_output_tokens=2048,
            ),
        )

        usage = reply.usage_metadata

        if usage is None:
            raise ValueError(
                "Gemini did not return token usage metadata"
            )

        if not reply.text:
            raise ValueError(
                "Gemini returned an empty response"
            )

        return ProviderReply(
            model=reply.model_version or self.model,
            text=reply.text,
            input_tokens=usage.prompt_token_count or 0,
            output_tokens=(
                (usage.candidates_token_count or 0)
                + (usage.thoughts_token_count or 0)
            ),
        )
