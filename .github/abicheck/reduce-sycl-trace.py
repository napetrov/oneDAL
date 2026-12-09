from collections import Counter
import json
from pathlib import Path
import sys

root = Path(sys.argv[1])
for p in sorted(root.rglob("events.jsonl")):
    rows = [json.loads(line) for line in p.read_text().splitlines()]
    variant = p.parent.name
    for stage in ("missing_dependency_manifest", "publish_snapshot", "publish_key", "graph_decode",
                  "live_dump", "snapshot_lookup", "snapshot_write"):
        counts = Counter()
        for row in rows:
            if row["stage"] != stage:
                continue
            key = (
                row.get("member"),
                " > ".join(row.get("caller", [])[:9]),
                str({k: row[k] for k in ("hit", "stable", "deps_valid", "deps", "unreadable_debug", "finisher",
                    "files", "trees") if k in row}),
            )
            counts[key] += 1
        for (member, stack, attributes), count in counts.items():
            print("::notice::" + json.dumps(dict(variant=variant, stage=stage, member=member, stack=stack,
                                                  attributes=attributes, count=count)), flush=True)
