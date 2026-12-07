"""Replay recorded fixture diagnoses through the proposal and policy contracts."""

import argparse
import csv
import json
from pathlib import Path

from member4.proposals.proposal_builder import build_proposal
from run_two_provider_study import FIXTURES, make_case

from verimlops.contracts import examples
from verimlops.contracts.actions import RestoreConfiguration, RouteModel
from verimlops.contracts.common import fingerprint
from verimlops.contracts.incidents import RankedDiagnosis
from verimlops.controller.policy import PolicyConfig, PolicyController


def approved_recipes(incident):
    current = incident.observed_state.identity
    route = RouteModel(
        action_type="ROUTE_TO_APPROVED_MODEL_REVISION", target=incident.resource,
        expected_identity=current, desired_identity=examples.proposal().action.desired_identity,
    )
    config = RestoreConfiguration(
        action_type="RESTORE_APPROVED_CONFIGURATION", target=incident.resource,
        expected_identity=current,
        desired_identity=current.model_copy(update={"configuration_digest": "sha256:" + "8" * 64}),
    )
    # The fixture catalog has reviewed replacements only for case 01 and case 04.
    return {"c01": route, "c04": config}


def replay(record, incident):
    row = record["row"]
    diagnosis = record["diagnosis"]
    base = {"case": row["case"], "arm": row["arm"], "scope": "SYNTHETIC_CONTROLLER_REPLAY"}
    if incident.evidence[0].content_digest != row["evidence_sha256"]:
        raise ValueError("Recorded evidence differs from the frozen fixture")
    action = approved_recipes(incident).get(row["case"])
    if diagnosis is None or action is None:
        reason = "NO_VALID_DIAGNOSIS" if diagnosis is None else "NO_APPROVED_FIXTURE_RECIPE"
        return {**base, "controller": "NOT_SUBMITTED", "reason": reason}
    diagnosis = RankedDiagnosis.model_validate_json(json.dumps(diagnosis))
    try:
        proposal = build_proposal(incident, diagnosis, action)
    except ValueError:
        return {**base, "controller": "NOT_SUBMITTED", "reason": "PROPOSAL_VALIDATION_FAILED"}
    target = action.desired_identity
    policy = PolicyController(PolicyConfig(
        policy_version="two-provider-fixture-policy",
        allowed_namespaces=[incident.resource.namespace],
        allowed_resources=[f"{incident.resource.kind}/{incident.resource.name}"],
        approved_image_digests=[target.image_digest],
        approved_model_digests=[target.model_digest],
        approved_feature_schema_digests=[target.feature_schema_digest],
        approved_configuration_digests=[target.configuration_digest],
        known_good_identity_digests=[fingerprint(target)],
        allow_restart=False, maximum_attempts=1,
        incident_deadline_seconds=60, authorization_ttl_seconds=30,
    ))
    decision = policy.evaluate(
        proposal, incident.observed_state, evaluated_at=proposal.timestamp,
        incident_started_at=proposal.timestamp,
    )
    return {
        **base, "controller": decision.status, "reason": "|".join(decision.reason_codes),
        "action": action.action_type, "proposal_schema_valid": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    study = parser.parse_args().study
    cases = {case: make_case(case, symptom, observation)[0]
             for case, symptom, _, observation in FIXTURES}
    with (study / "diagnoses.jsonl").open(encoding="utf-8") as source:
        records = [json.loads(line) for line in source]
    rows = [replay(record, cases[record["row"]["case"]]) for record in records]
    with (study / "policy_replay.csv").open("x", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, list(dict.fromkeys(key for row in rows for key in row)))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
