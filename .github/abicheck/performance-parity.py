import hashlib
import json
import sys
from pathlib import Path


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(obj):
    return hashlib.sha256(encode(obj).encode()).hexdigest()


def canonical_findings(records):
    return sorted(records or [], key=encode)


def identity_findings(records):
    keys = ("id", "finding_id", "kind", "symbol", "effective_verdict", "severity",
            "impact", "change_kind", "change_status", "cross_source_evolution")
    return canonical_findings([{k:r[k] for k in keys if k in r} for r in records or []])

result = {"variant": sys.argv[1], "profiles": {}}
for p in sorted(Path(sys.argv[2]).glob("*.json")):
    doc = json.loads(p.read_text())
    libs = sorted(doc["libraries"], key=lambda x:x["library"])
    profile = {"verdict":doc["verdict"], "fields":{}, "finding_count":0}
    identity = []
    for lib in libs:
        fs = lib.get("findings", [])
        profile["finding_count"] += lib.get("findings_total_count",len(fs))
        identity.append((lib["library"], lib["verdict"], identity_findings(fs)))
    profile["fields"]["finding_identity"] = digest(identity)
    for key in ("edge_coverage", "analysis_assurance", "change_inventory", "findings"):
        profile["fields"][key] = digest([
            (lib["library"], canonical_findings(lib.get(key)) if key=="findings" else lib.get(key))
            for lib in libs
        ])
    profile["fields"]["release_inventory"] = digest(doc.get("change_inventory"))
    profile["fields"]["dependency_changes"] = digest(doc.get("dependency_changes"))
    result["profiles"][p.name] = profile
assert len(result["profiles"]) == 2
print("::notice::" + encode(result),flush=True)
