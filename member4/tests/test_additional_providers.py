from types import SimpleNamespace
from unittest.mock import Mock
import json

import pytest

from member4.providers import (
    common,
    gemini_adapter,
    llama_adapter,
    claude_adapter,
)


DIAGNOSIS = json.dumps({
    "suspected_root_cause": "Inference unavailable",
    "confidence": 0.9,
    "reason": "Connection refused",
})


@pytest.mark.parametrize("retry", [False, True])
def test_gemini_adapter(monkeypatch, retry):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    client_factory = Mock()

    monkeypatch.setattr(
        gemini_adapter.genai,
        "Client",
        client_factory,
    )

    generate = (
        client_factory.return_value
        .models.generate_content
    )

    valid_reply = SimpleNamespace(
        model_version="mock-gemini",
        text=DIAGNOSIS,
        usage_metadata=SimpleNamespace(
            prompt_token_count=43,
            candidates_token_count=12,
            thoughts_token_count=3,
        ),
    )

    invalid_reply = SimpleNamespace(
        model_version="mock-gemini",
        text="invalid JSON",
        usage_metadata=SimpleNamespace(
            prompt_token_count=40,
            candidates_token_count=10,
            thoughts_token_count=2,
        ),
    )

    if retry:
        generate.side_effect = [
            invalid_reply,
            valid_reply,
        ]
    else:
        generate.return_value = valid_reply

    result = gemini_adapter.GeminiAdapter().analyze(
        {"error": "Connection refused"}
    )

    assert result.model == "mock-gemini"
    assert result.content == json.loads(DIAGNOSIS)
    assert result.input_tokens == (83 if retry else 43)
    assert result.output_tokens == (27 if retry else 15)
    assert result.latency_ms >= 0
    assert generate.call_count == (2 if retry else 1)

    assert (
        client_factory.call_args.kwargs["api_key"]
        == "test-key"
    )


@pytest.mark.parametrize("retry", [False, True])
def test_llama_adapter(monkeypatch, retry):
    monkeypatch.setenv("LLAMA_API_KEY", "test-key")
    monkeypatch.setenv(
        "LLAMA_BASE_URL",
        "https://api.groq.com/openai/v1",
    )

    client_factory = Mock()

    monkeypatch.setattr(
        llama_adapter,
        "OpenAI",
        client_factory,
    )

    create = (
        client_factory.return_value
        .chat.completions.create
    )

    valid_reply = SimpleNamespace(
        model="mock-llama",
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=DIAGNOSIS
                )
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=43,
            completion_tokens=12,
        ),
    )

    invalid_reply = SimpleNamespace(
        model="mock-llama",
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content="invalid JSON"
                )
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=40,
            completion_tokens=10,
        ),
    )

    if retry:
        create.side_effect = [
            invalid_reply,
            valid_reply,
        ]
    else:
        create.return_value = valid_reply

    result = llama_adapter.LlamaAdapter().analyze(
        {"error": "Connection refused"}
    )

    assert result.model == "mock-llama"
    assert result.content == json.loads(DIAGNOSIS)
    assert result.input_tokens == (83 if retry else 43)
    assert result.output_tokens == (22 if retry else 12)
    assert result.latency_ms >= 0
    assert create.call_count == (2 if retry else 1)

    kwargs = client_factory.call_args.kwargs

    assert kwargs["api_key"] == "test-key"
    assert kwargs["timeout"] == 30.0
    assert kwargs["max_retries"] == 0


@pytest.mark.parametrize(
    ("adapter_class", "key_variable"),
    [
        (
            gemini_adapter.GeminiAdapter,
            "GEMINI_API_KEY",
        ),
        (
            llama_adapter.LlamaAdapter,
            "LLAMA_API_KEY",
        ),
    ],
)
def test_missing_api_key(
    monkeypatch,
    adapter_class,
    key_variable,
):
    monkeypatch.setattr(
        common,
        "load_dotenv",
        lambda *args, **kwargs: None,
    )

    monkeypatch.delenv(
        key_variable,
        raising=False,
    )

    with pytest.raises(
        common.ProviderConfigurationError,
        match=key_variable,
    ):
        adapter_class()


def test_claude_markdown_response(monkeypatch):
    monkeypatch.setenv(
        "ANTHROPIC_API_KEY",
        "test-key",
    )

    client_factory = Mock()

    monkeypatch.setattr(
        claude_adapter,
        "Anthropic",
        client_factory,
    )

    create = (
        client_factory.return_value
        .messages.create
    )

    create.return_value = SimpleNamespace(
        model="mock-claude",
        content=[
            SimpleNamespace(
                type="text",
                text=f"```json\n{DIAGNOSIS}\n```",
            )
        ],
        usage=SimpleNamespace(
            input_tokens=148,
            output_tokens=127,
        ),
    )

    result = claude_adapter.ClaudeAdapter().analyze(
        {"error": "Connection refused"}
    )

    assert result.model == "mock-claude"
    assert result.content == json.loads(DIAGNOSIS)
    assert result.input_tokens == 148
    assert result.output_tokens == 127
    assert result.latency_ms >= 0
    assert create.call_count == 1
