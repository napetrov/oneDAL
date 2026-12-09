import collections
import json
import sys
from pathlib import Path

def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))

def docs(root):
    return {p.name: json.loads(p.read_text()) for p in Path(root).rglob("*.json")}

def libdocs(doc):
    return {row["library"]: row for row in doc["libraries"]}

def key_diffs(left, right):
    return sorted(key for key in left.keys() | right.keys() if left.get(key) != right.get(key))

def count_records(rows):
    return collections.Counter(encode(row) for row in rows)

def record_diffs(left, right):
    left_count = count_records(left)
    right_count = count_records(right)
    lost = left_count - right_count
    gained = right_count - left_count
    scan = ("id", "finding_id", "kind", "symbol", "effective_verdict", "severity", "impact")
    return {
        "only_base": lost.total(), "only_combined": gained.total(),
        "base_samples": [{key: str(record[key])[:160] for key in scan if key in record}
                         for record in map(json.loads, list(lost)[:2])],
        "combined_samples": [{key: str(record[key])[:160] for key in scan if key in record}
                             for record in map(json.loads, list(gained)[:2])],
    }

left, right = map(docs, sys.argv[1:])
assert left.keys() == right.keys() and len(left) == 2
for profile in sorted(left):
    topdiff = key_diffs(left[profile], right[profile])
    lib_left, lib_right = libdocs(left[profile]), libdocs(right[profile])
    assert lib_left.keys() == lib_right.keys()
    libs = {}
    for name in sorted(lib_left):
        a, b = lib_left[name], lib_right[name]
        changed = key_diffs(a, b)
        if changed:
            libs[name] = {"fields": changed}
            if "findings" in changed:
                libs[name]["findings"] = record_diffs(a.get("findings", []), b.get("findings", []))
    print("::notice::" + encode({"profile": profile, "top_fields": topdiff, "libs": libs}), flush=True)

for root in sys.argv[1:]:
    trace = next(Path(root).rglob("cold.jsonl"))
    rows = [json.loads(line) for line in trace.read_text().splitlines()]
    stacks = collections.Counter(row["caller"] for row in rows if row["stage"] == "graph_decode")
    print("::notice::" + encode({"root": root, "graph_stacks": stacks}), flush=True)
