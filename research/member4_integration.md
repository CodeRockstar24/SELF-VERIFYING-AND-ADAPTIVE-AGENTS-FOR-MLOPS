# Member 4 — multi-LLM diagnosis and proposal layer

## Implemented locally

- One provider protocol for GPT/OpenAI, Claude/Anthropic, Gemini, and local
  Llama/Ollama.
- Opt-in HTTP adapters using the existing `httpx` dependency.
- A recorded-response adapter for offline, deterministic and zero-cost experiments.
- A bounded prompt containing only the public `IncidentBundle`.
- Strict JSON parsing that rejects Markdown wrappers, duplicate keys, extra fields,
  oversized responses, fabricated evidence IDs, and uncontrolled actions.
- Deterministic multi-provider voting and reciprocal-rank aggregation; an LLM does
  not judge other LLMs.
- Conversion to the existing `RankedDiagnosis` and `ActionProposal` contracts.
- Controller-supplied approved identities: an LLM recommends an action category but
  cannot invent the digest that is executed.
- Unit tests and a four-provider recorded demonstration.

## Run the offline demonstration

```powershell
.\.venv\Scripts\python.exe scripts\run_member4_demo.py
```

The fixture in `examples/member4/recorded_decisions.v1.json` is explicitly recorded
and synthetic. It does not claim that live GPT, Gemini, Claude, or Llama requests
were executed.

## Optional live providers

Live calls require user-owned credentials supplied at runtime, never committed to
GitHub. The repository intentionally contains no keys. OpenAI uses the Responses
API, Anthropic uses the Messages API, Gemini uses `generateContent`, and local
Llama uses Ollama's chat endpoint. Model names are configuration, not hard-coded
research claims.

Live integration remains opt-in because credentials, provider billing, rate limits,
and model availability belong to the experiment operator. Every live response must
pass the same strict parser and Member 1 controller as a recorded response.

