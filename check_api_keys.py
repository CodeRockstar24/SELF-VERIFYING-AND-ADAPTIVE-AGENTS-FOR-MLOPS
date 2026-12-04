from http.client import HTTPException, HTTPSConnection
from pathlib import Path

from dotenv import dotenv_values


def check_key(name: str, host: str, headers: dict[str, str]) -> bool:
    connection = HTTPSConnection(host, timeout=10)
    try:
        connection.request("GET", "/v1/models", headers=headers)
        response = connection.getresponse()
        status = response.status
        content_type = response.getheader("Content-Type", "").split(";")[0].strip()
    except (OSError, HTTPException):
        print(f"{name}: could not connect. Check your network and try again.")
        return False
    except ValueError:
        print(f"{name}: the key contains invalid characters.")
        return False
    finally:
        connection.close()

    if status == 200 and content_type == "application/json":
        print(f"{name}: key works.")
        return True

    messages = {
        200: "unexpected response",
        401: "key rejected",
        403: "access denied",
        429: "rate limited, so the key could not be verified",
    }
    print(f"{name}: {messages.get(status, 'could not verify the key')} (HTTP {status}).")
    return False


def main() -> int:
    env_file = Path(__file__).resolve().parent / "member4" / ".env"
    values = dotenv_values(env_file, interpolate=False)
    openai_key = (values.get("OPENAI_API_KEY") or "").strip()
    anthropic_key = (values.get("ANTHROPIC_API_KEY") or "").strip()

    checks = (
        (
            "OpenAI", "api.openai.com", "OPENAI_API_KEY", openai_key,
            {"Authorization": f"Bearer {openai_key}"},
        ),
        (
            "Anthropic", "api.anthropic.com", "ANTHROPIC_API_KEY", anthropic_key,
            {"x-api-key": anthropic_key, "anthropic-version": "2023-06-01"},
        ),
    )
    failed = False
    for name, host, variable, key, headers in checks:
        if not key:
            print(f"{name}: {variable} is missing from member4/.env.")
            failed = True
        elif not check_key(name, host, headers):
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
