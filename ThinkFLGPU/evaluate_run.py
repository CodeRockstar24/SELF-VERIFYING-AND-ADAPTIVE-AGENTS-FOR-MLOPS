import csv
import glob
import json
import re
from pathlib import Path

root = Path("data/2022-03-20-cloudbed2")
files = glob.glob(str(root / "result" / "conversation_trace_*.txt"))
files.sort(key=lambda p: int(re.search(r"_(\d+)\.txt$", p).group(1)))

decoder = json.JSONDecoder()
call_re = re.compile(
    r'"name"\s*:\s*"print_results"\s*,\s*"arguments"\s*:\s*'
    r'("(?:\\.|[^"\\])*")',
    re.S,
)
fence_re = re.compile(r"```(?:json)?\s*(.*?)```", re.S)

def collect(obj, field, found):
    if isinstance(obj, dict):
        value = obj.get(field)
        if isinstance(value, (str, int, float)):
            found.append(str(value))
        for child in obj.values():
            collect(child, field, found)
    elif isinstance(obj, list):
        for child in obj:
            collect(child, field, found)

rows = []
for filename in files:
    number = int(re.search(r"_(\d+)\.txt$", filename).group(1))
    label_file = root / "labels" / f"trace_{number}_label.json"
    if not label_file.exists():
        continue

    label = json.loads(label_file.read_text(encoding="utf-8"))
    text = Path(filename).read_text(encoding="utf-8", errors="replace")
    found = []

    for match in call_re.finditer(text):
        try:
            args = json.loads(match.group(1))
            if isinstance(args, str):
                args, _ = decoder.raw_decode(args.strip())
            if isinstance(args, dict) and "root_causes" in args:
                found.append((match.start(), args, "print_results"))
        except (json.JSONDecodeError, TypeError):
            pass

    for match in fence_re.finditer(text):
        try:
            obj, _ = decoder.raw_decode(match.group(1).strip())
            if isinstance(obj, dict) and "root_causes" in obj:
                found.append((match.start(), obj, "fenced_json"))
        except json.JSONDecodeError:
            pass

    prediction = max(found, key=lambda item: item[0]) if found else None
    level = str(label.get("level", ""))
    truth = str(label.get("cmdb_id", ""))
    candidates = []

    if prediction:
        collect(prediction[1].get("root_causes", []), level, candidates)

    rows.append({
        "trace": number,
        "label_level": level,
        "ground_truth": truth,
        "predicted_candidates": "; ".join(dict.fromkeys(candidates)),
        "prediction_source": prediction[2] if prediction else "",
        "exact_match": any(c.casefold() == truth.casefold() for c in candidates),
        "prediction_parsed": prediction is not None,
    })

if not rows:
    raise SystemExit("No matching conversation and label files were found.")

output = root / "final_results.csv"
with output.open("w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)

parsed = sum(row["prediction_parsed"] for row in rows)
hits = sum(row["exact_match"] for row in rows)
print(f"Saved {len(rows)} labeled traces to {output}")
print(f"Parsed predictions: {parsed}/{len(rows)}")
print(f"Exact matches: {hits}/{len(rows)} labeled traces")
