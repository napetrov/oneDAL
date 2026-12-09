import collections
import hashlib
import json
import sys
from pathlib import Path


def summary(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    groups = collections.defaultdict(list)
    for row in rows:
        groups[row["stage"]].append(row)
    out = {}
    for key, hits in groups.items():
        out[key] = {"n": len(hits), "cpu": round(sum(x.get("cpu", 0) for x in hits), 2),
                    "wall": round(sum(x.get("wall", 0) for x in hits), 2)}
    if "graph_decode" in groups:
        callers = collections.Counter(next(
            (label for label in ("_check_private_header_leak", "edge_coverage_report", "public_enum_arguments", "internal_leak")
             if label in row["caller"]), row["caller"].split("/")[-1]
        ) for row in groups["graph_decode"])
        out["graph_callers"] = dict(callers)
    if "closure-gate" in groups:
        rows = groups["closure-gate"]
        out["closure_gate"] = {
            "with_marker_risk": sum(row["inline_markers_possible"] for row in rows),
            "detached": sum(row["detached_graph"] for row in rows),
            "walks_skipped": sum(row["skipped_flat_walk"] for row in rows),
        }
    return out


def reports(directory):
    for path in sorted(directory.glob("*.json")):
        doc = json.loads(path.read_text())
        labs = doc["libraries"]
        assert len(labs) == 6, (path, len(labs))
        stable = {
            key: doc.get(key) for key in ("verdict","exit","change_inventory","dependency_changes")
        }
        stable["libraries"] = [
            {key: lib.get(key) for key in (
                "library","verdict","findings","findings_total_count","change_inventory",
                "edge_coverage","analysis_assurance",
            )}
            for lib in labs
        ]
        data = json.dumps(stable,sort_keys=True).encode()
        yield {"file":path.name,"sha256":hashlib.sha256(data).hexdigest(),"verdict":doc["verdict"],
               "libraries":[[m["library"],m["verdict"]] for m in labs]}


if __name__ == "__main__":
    path = Path(sys.argv[2])
    payload = {"case": sys.argv[1], "phases": summary(path), "reports": list(reports(Path(sys.argv[3]))),
               "elapsed_seconds": float(sys.argv[4]), "exit": int(sys.argv[5])}
    assert len(payload["reports"]) == 2, payload
    print("::notice::"+json.dumps(payload,separators=(",",":")))
