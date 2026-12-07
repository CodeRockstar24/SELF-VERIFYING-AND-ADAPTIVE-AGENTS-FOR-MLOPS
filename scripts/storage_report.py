"""Measure logical workspace/Python sizes without deleting files or following links."""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path


def measure(path: Path) -> tuple[int, int, list[str]]:
    total = 0
    count = 0
    errors: list[str] = []
    if not path.is_dir():
        return 0, 0, [f"Not an accessible directory: {path}"]

    def record_error(error: OSError) -> None:
        errors.append(str(error))

    for folder, directories, filenames in os.walk(path, onerror=record_error, followlinks=False):
        directories[:] = [name for name in directories if not (Path(folder) / name).is_symlink()]
        for filename in filenames:
            file_path = Path(folder) / filename
            if file_path.is_symlink():
                continue
            try:
                total += file_path.stat().st_size
                count += 1
            except OSError as exc:
                errors.append(str(exc))
    return total, count, errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--budget-gb", type=float, default=5.0, help="Decimal GB cap (default: 5)")
    parser.add_argument("--extra-path", type=Path, action="append", default=[])
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    args = parser.parse_args()
    if not 0 < args.budget_gb <= 6:
        parser.error("Budget must be greater than 0 and no more than 6 GB.")

    root = Path(__file__).resolve().parents[1]
    candidates = [root, Path(sys.base_prefix).resolve(), *args.extra_path]
    unique_paths: list[Path] = []
    for path in sorted({path.resolve() for path in candidates}, key=lambda item: len(item.parts)):
        if not any(path.is_relative_to(parent) for parent in unique_paths):
            unique_paths.append(path)

    rows: list[dict[str, object]] = []
    total = 0
    errors: list[str] = []
    for path in unique_paths:
        size, count, path_errors = measure(path)
        total += size
        errors.extend(path_errors)
        rows.append({"path": str(path), "bytes": size, "files": count, "gb": round(size / 1e9, 4)})

    over_budget = total > args.budget_gb * 1e9
    status = "INCOMPLETE" if errors else "OVER_BUDGET" if over_budget else "WITHIN_BUDGET"
    report = {
        "status": status,
        "measurement": "Logical file sizes; not physical allocation or total installation delta",
        "components": rows,
        "total_bytes": total,
        "total_gb": round(total / 1e9, 4),
        "budget_gb": args.budget_gb,
        "free_disk_gb": round(shutil.disk_usage(root).free / 1e9, 3),
        "errors": errors,
        "exclusions": "Unlisted installer caches, editor extensions, and OneDrive copies",
    }
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Storage: {status}")
        for row in rows:
            print(f"  {row['gb']} GB  {row['path']}")
        print(f"Total measured: {total / 1e9:.3f} GB / {args.budget_gb:.1f} GB cap")
        print(report["measurement"])
        for error in errors:
            print(f"Could not measure: {error}")
    return 1 if errors or over_budget else 0


if __name__ == "__main__":
    raise SystemExit(main())
