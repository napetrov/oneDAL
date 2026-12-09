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

def diff(a,b,path=()):
    if a == b:
        return
    if isinstance(a,dict) and isinstance(b,dict):
        for key in sorted(a.keys() | b.keys()):
            yield from diff(a.get(key), b.get(key), (*path,key))
    elif isinstance(a,list) and isinstance(b,list) and len(a)==len(b):
        for i,(left,right) in enumerate(zip(a,b)):
            yield from diff(left,right,(*path,str(i)))
    else:
        yield ["/".join(path),a,b]

for reference in sorted((root/"control-a").glob("*-*.json")):
    variant = root/"fixed"/reference.name
    if not variant.exists():
        continue
    old,new = [{lib["library"]: lib for lib in json.loads(p.read_text())["libraries"]} for p in (reference, variant)]
    for name,lib in old.items():
        if "_dpc" in name:
            new_lib=new[name]
            changes=list(diff(lib.get("analysis_assurance"),new_lib.get("analysis_assurance")))
            for fields in changes:
                print("::notice::"+json.dumps(dict(profile=reference.name,library=name,assurance_delta=fields),ensure_ascii=True),flush=True)
