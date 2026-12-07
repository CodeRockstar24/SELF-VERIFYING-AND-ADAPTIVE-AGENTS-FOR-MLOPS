# Experimental arms

| Arm | Proposer | Policy gate | Sustained verifier | Compensation | Intended comparison |
|---|---|---:|---:|---:|---|
| B0 | None | No | No | No | No-remediation reference |
| B1 | LLM | No execution | No | No | Proposal quality only |
| B2 | LLM | No | No independent gate | No | Unsafe direct execution |
| B3 | LLM | Yes | Single window | No | Policy and transient checking |
| B4 | Deterministic rule | Yes | Yes | Optional | Non-LLM operational baseline |
| A1 | Single LLM | Yes | Yes | No | Independent verification effect |
| A2 | Single LLM | Yes | Yes | Yes | Compensation effect |
| A3 | Collaborative LLM | Yes | Yes | Yes | Proposal strategy effect |

All comparative arms must use the same matched fault blocks, evidence budget,
serving horizon, final audit, and cleanup rules. If the team changes an arm, it
must version the manifest rather than silently editing completed results.

