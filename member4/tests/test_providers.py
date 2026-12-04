from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from member4.providers import claude_adapter, common, openai_adapter
from member4.providers.base import LLMResponse


@pytest.fixture(autouse=True)
def ignore_local_credentials(monkeypatch):
    monkeypatch.setattr(common, "load_dotenv", Mock())


@pytest.mark.parametrize(
    ("adapter_module", "adapter_class", "client_name", "key_variable", "endpoint"),
    [
        (openai_adapter, openai_adapter.OpenAIAdapter, "OpenAI", "OPENAI_API_KEY", "responses"),
        (claude_adapter, claude_adapter.ClaudeAdapter, "Anthropic", "ANTHROPIC_API_KEY", "messages"),
    ],
)
@pytest.mark.parametrize("retry", [False, True])
def test_adapter_analyzes_incident(
    monkeypatch, adapter_module, adapter_class, client_name, key_variable, endpoint, retry
):
    monkeypatch.setenv(key_variable, "test-key")
    client_factory = Mock()
    monkeypatch.setattr(adapter_module, client_name, client_factory)
    diagnosis = '{"suspected_root_cause":"Database unavailable","confidence":0.82,"reason":"Connection refused"}'
    response = SimpleNamespace(
        model="mock-model",
        output_text=diagnosis,
        content=[SimpleNamespace(type="text", text=diagnosis)],
        usage=SimpleNamespace(input_tokens=43, output_tokens=12),
    )
    create = getattr(client_factory.return_value, endpoint).create
    create.return_value = response
    if retry:
        create.side_effect = [
            SimpleNamespace(
                model="mock-model",
                output_text="invalid JSON",
                content=[SimpleNamespace(type="text", text="invalid JSON")],
                usage=SimpleNamespace(input_tokens=40, output_tokens=10),
            ),
            response,
        ]

    result = adapter_class().analyze({"error": "Connection refused"})

    assert isinstance(result, LLMResponse)
    assert result.model == "mock-model"
    assert result.content["suspected_root_cause"] == "Database unavailable"
    assert (result.input_tokens, result.output_tokens) == ((83, 22) if retry else (43, 12))
    client_factory.assert_called_once()
    assert client_factory.call_args.kwargs["api_key"] == "test-key"
    assert client_factory.call_args.kwargs["timeout"] == 30.0
    assert client_factory.call_args.kwargs["max_retries"] == 0
    assert create.call_count == (2 if retry else 1)


@pytest.mark.parametrize(
    ("adapter_class", "key_variable"),
    [
        (openai_adapter.OpenAIAdapter, "OPENAI_API_KEY"),
        (claude_adapter.ClaudeAdapter, "ANTHROPIC_API_KEY"),
    ],
)
def test_missing_key_names_the_required_setting(monkeypatch, adapter_class, key_variable):
    monkeypatch.delenv(key_variable, raising=False)

    with pytest.raises(common.ProviderConfigurationError, match=key_variable):
        adapter_class()
