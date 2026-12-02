# Exported contracts

`v1/` contains deterministic Pydantic JSON Schema exports for schema version
`1.0.0`. Edit the Python models, then run `scripts/export_contracts.py`; do not
hand-edit generated schemas. `scripts/validate_contracts.py` detects missing or
stale exports and validates the explicitly synthetic wire examples.
