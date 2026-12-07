import os
from pathlib import Path

from dotenv import load_dotenv

from member4.providers.claude_adapter import ClaudeAdapter
from member4.providers.common import ProviderConfigurationError
from member4.providers.openai_adapter import OpenAIAdapter
from member4.providers.gemini_adapter import GeminiAdapter
from member4.providers.llama_adapter import LlamaAdapter


def has_api_key(variable: str) -> bool:
    value = os.getenv(variable, "").strip().lower()

    if not value:
        return False

    placeholders = {
        "placeholder",
        "your_api_key",
        "your_api_key_here",
        "your_key_here",
        "replace_me",
        "changeme",
        "pending",
        "none",
        "todo",
    }

    return (
        value not in placeholders
        and not value.startswith("your_")
        and not value.startswith("replace_")
        and not value.startswith("<")
    )


def main() -> int:
    load_dotenv(
        Path(__file__).resolve().parent
        / "member4"
        / ".env"
    )

    incident = {
        "incident_id": "incident_001",
        "service": "prediction-api",
        "error": "Connection refused to database",
        "http_status": 500,
    }

    providers = [
        ("GPT", OpenAIAdapter, "OPENAI_API_KEY"),
        ("Claude", ClaudeAdapter, "ANTHROPIC_API_KEY"),
        ("Gemini", GeminiAdapter, "GEMINI_API_KEY"),
        ("Llama", LlamaAdapter, "LLAMA_API_KEY"),
    ]

    results = {}

    print("=" * 60)
    print("VeriMLOps - Live LLM Provider Testing")
    print("=" * 60)

    for name, adapter_class, key_variable in providers:
        print(f"\nTesting {name}...", flush=True)

        if not has_api_key(key_variable):
            results[name] = "SKIPPED"
            print(
                f"{name} skipped: "
                f"{key_variable} is not configured."
            )
            continue

        try:
            result = adapter_class().analyze(incident)

        except ProviderConfigurationError:
            results[name] = "FAILED"
            print(f"{name} failed: Configuration error")

        except Exception as error:
            results[name] = "FAILED"

            status_code = getattr(
                error, "status_code", None
            )

            status = (
                f" (HTTP {status_code})"
                if isinstance(status_code, int)
                else ""
            )

            error_code = getattr(error, "code", None)

            if error_code in (
                "insufficient_quota",
                "rate_limit_exceeded",
            ):
                status += f" [{error_code}]"

            if (
                error.__cause__ is not None
                and status_code is None
            ):
                status += (
                    f" (caused by "
                    f"{type(error.__cause__).__name__})"
                )

            print(
                f"{name} failed: "
                f"{type(error).__name__}{status}"
            )

        else:
            results[name] = "PASSED"

            print("Status: PASSED")
            print("Model:", result.model)
            print("Diagnosis:", result.content)
            print(
                "Latency:",
                round(result.latency_ms, 2),
                "ms",
            )
            print("Input tokens:", result.input_tokens)
            print("Output tokens:", result.output_tokens)
            print(
                "Total tokens:",
                result.input_tokens + result.output_tokens,
            )

            if result.estimated_cost_usd is None:
                print("Estimated cost: Not configured")
            else:
                print(
                    "Estimated cost:",
                    f"${result.estimated_cost_usd:.6f}",
                )

    passed = sum(
        status == "PASSED"
        for status in results.values()
    )

    failed = sum(
        status == "FAILED"
        for status in results.values()
    )

    skipped = sum(
        status == "SKIPPED"
        for status in results.values()
    )

    print("\n" + "=" * 60)
    print("LIVE PROVIDER TEST SUMMARY")
    print("=" * 60)

    for name, status in results.items():
        print(f"{name:<12} {status}")

    print("-" * 60)
    print(f"Passed:  {passed}")
    print(f"Failed:  {failed}")
    print(f"Skipped: {skipped}")
    print(f"Total:   {len(providers)}")
    print("=" * 60)

    if failed:
        return 1

    if passed == 0:
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
