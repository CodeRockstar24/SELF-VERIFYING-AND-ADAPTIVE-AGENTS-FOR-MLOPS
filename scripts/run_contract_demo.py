"""Run a local synthetic contract handoff; this is not recovery evidence."""

import json

from verimlops.adapters import InMemoryExecutor, StaticProposer
from verimlops.contracts.examples import diagnosis, incident, proposal, request, state
from verimlops.contracts.incidents import agent_payload


def main() -> int:
    proposer = StaticProposer(diagnosis(), proposal())
    public_incident = incident()
    ranked = proposer.diagnose(public_incident)
    proposed = proposer.propose(public_incident, ranked)
    executor = InMemoryExecutor(state())
    execution = executor.execute(request(dry_run=True))
    print(
        json.dumps(
            {
                "scope": "synthetic contract handoff only",
                "proposer_payload_bytes": len(agent_payload(public_incident).encode()),
                "top_diagnosis": ranked.candidates[0].entity_id,
                "action_type": proposed.action.action_type,
                "execution_status": execution.status,
                "mutation_state": execution.mutation_state,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
