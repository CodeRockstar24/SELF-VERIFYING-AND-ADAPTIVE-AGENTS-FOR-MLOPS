import os
import re

from anthropic import Anthropic

from .base import BaseLLMAdapter, ProviderReply
from .common import get_api_key


class ClaudeAdapter(BaseLLMAdapter):
    pricing_prefix = "ANTHROPIC"

    def __init__(self):
        api_key = get_api_key("ANTHROPIC_API_KEY")
        self.model = os.getenv(
            "ANTHROPIC_MODEL",
            "claude-haiku-4-5-20251001"
        )

        self.client = Anthropic(
            api_key=api_key,
            timeout=30.0,
            max_retries=0,
            default_headers={"Accept-Encoding": "gzip"},
        )

    def _complete(
        self,
        instructions: str,
        prompt: str
    ) -> ProviderReply:

        reply = self.client.messages.create(
            model=self.model,
            max_tokens=500,
            system=instructions,
            messages=[
                {"role": "user", "content": prompt}
            ],
        )

        text = "".join(
            block.text
            for block in reply.content
            if block.type == "text"
        ).strip()

        # Remove an enclosing Markdown code fence.
        match = re.fullmatch(
            r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```",
            text,
            flags=re.DOTALL | re.IGNORECASE,
        )

        if match:
            text = match.group(1).strip()

        return ProviderReply(
            reply.model,
            text,
            reply.usage.input_tokens,
            reply.usage.output_tokens,
        )
