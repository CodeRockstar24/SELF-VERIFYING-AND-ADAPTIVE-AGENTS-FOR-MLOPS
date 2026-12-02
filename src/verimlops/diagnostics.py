"""Local import and native-library checks, not recovery experiments."""

import importlib
import importlib.metadata
import json
import platform
import sqlite3
import sys

DEPENDENCIES = {
    "pydantic": "pydantic",
    "httpx": "httpx",
    "PyYAML": "yaml",
    "numpy": "numpy",
    "scipy": "scipy",
    "pytest": "pytest",
    "pytest-cov": "pytest_cov",
    "ruff": "ruff",
    "mypy": "mypy",
    "matplotlib": "matplotlib",
    "pypdf": "pypdf",
    "setuptools": "setuptools",
}


def run_doctor() -> int:
    checks: dict[str, str] = {}
    issues: list[str] = []
    if sys.version_info[:2] != (3, 14):
        issues.append("This locked setup requires Python 3.14.")
    if sys.prefix == sys.base_prefix:
        issues.append("Use the project .venv interpreter rather than base Python.")

    for distribution, module in DEPENDENCIES.items():
        try:
            importlib.import_module(module)
            checks[distribution] = importlib.metadata.version(distribution)
        except Exception as exc:
            issues.append(f"{distribution}: {type(exc).__name__}: {exc}")

    try:
        import numpy as np
        from scipy import stats

        coefficients = np.array([[2.0, 0.0], [0.0, 4.0]])
        solution = np.linalg.solve(coefficients, np.array([4.0, 8.0]))
        if not np.allclose(solution, [2.0, 2.0]) or not np.isclose(stats.norm.cdf(0), 0.5):
            raise RuntimeError("Unexpected native numerical-library output")
        checks["native_numerics"] = "PASS (NumPy linear algebra and SciPy statistics)"
    except Exception as exc:
        issues.append(f"Native numerical libraries: {type(exc).__name__}: {exc}")

    try:
        connection = sqlite3.connect(":memory:")
        try:
            connection.execute("CREATE TABLE setup_check (value TEXT NOT NULL)")
            connection.execute("INSERT INTO setup_check VALUES (?)", ("ok",))
            connection.commit()
            if connection.execute("SELECT value FROM setup_check").fetchone() != ("ok",):
                raise RuntimeError("SQLite round trip failed")
        finally:
            connection.close()
        checks["sqlite3"] = sqlite3.sqlite_version
    except Exception as exc:
        issues.append(f"SQLite: {type(exc).__name__}: {exc}")

    print(
        json.dumps(
            {
                "status": "PASS" if not issues else "FAIL",
                "scope": (
                    "Dependency doctor only; controller/verifier are covered by pytest, "
                    "and no live recovery is claimed."
                ),
                "python": platform.python_version(),
                "interpreter": sys.executable,
                "checks": checks,
                "issues": issues,
            },
            indent=2,
        )
    )
    return 1 if issues else 0
