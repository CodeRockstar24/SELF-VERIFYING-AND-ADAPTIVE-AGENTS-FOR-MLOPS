from member4.providers.claude_adapter import ClaudeAdapter
from member4.providers.common import ProviderConfigurationError
from member4.providers.openai_adapter import OpenAIAdapter


def main() -> int:
    incident = {
        "incident_id": "incident_001",
        "service": "prediction-api",
        "error": "Connection refused to database",
        "http_status": 500,
    }

    failed = False
    for name, adapter_class in (("GPT", OpenAIAdapter), ("Claude", ClaudeAdapter)):
        print(f"\nTesting {name}...", flush=True)
        try:
            result = adapter_class().analyze(incident)
        except ProviderConfigurationError as error:
            failed = True
            print(f"{name} failed: {error}")
        except Exception as error:
            failed = True
            status_code = getattr(error, "status_code", None)
            status = f" (HTTP {status_code})" if isinstance(status_code, int) else ""
            error_code = getattr(error, "code", None)
            if error_code in ("insufficient_quota", "rate_limit_exceeded"):
                status += f" [{error_code}]"
            if error.__cause__ is not None and status_code is None:
                status += f" (caused by {type(error.__cause__).__name__})"
            # Provider error bodies can contain sensitive request details.
            print(f"{name} failed: {type(error).__name__}{status}")
        else:
            print("Model:", result.model)
            print("Diagnosis:", result.content)
            print("Latency:", round(result.latency_ms, 2), "ms")
            print("Input tokens:", result.input_tokens)
            print("Output tokens:", result.output_tokens)
            print("Estimated cost:", result.estimated_cost_usd)

    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
