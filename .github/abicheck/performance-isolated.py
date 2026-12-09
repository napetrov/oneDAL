import copy
import hashlib
import json
import os
import sys
import time
from pathlib import Path

from abicheck.checker import compare
from abicheck.serialization import load_bundle_facts
from abicheck.storage.snapshot_encode import snapshot_content_digest

sys.path.insert(0, str(Path(__file__).parent))
from performance_phases import summary  # copied to importable filename by workflow

profile, variant, trace = sys.argv[1:]
os.environ["ABICHECK_CLIENT_BASELINE_PROFILE"] = profile + ".bundlefacts.zip"
os.environ["ABIX"] = "" if variant == "base" else variant
# FEATURES is read at import time; the workflow also exports this value.
start = time.perf_counter()
facts = load_bundle_facts(Path("release-baseline.zip"), max_json_object_nodes=25_000_000)
load_s = time.perf_counter() - start
rows = []
for name in ("libonedal_dpc.so", "libonedal_parameters_dpc.so"):
    stored = facts.per_library_snapshots[name]
    old, new = copy.deepcopy(stored), copy.deepcopy(stored)
    started = time.perf_counter()
    result = compare(old, new)
    elapsed = time.perf_counter() - started
    stable = (str(result.verdict), repr(result.changes), result.edge_coverage,
              repr(result.analysis_assurance))
    sha = hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()
    rows.append({"library":name,"time":round(elapsed,2),"sha":sha,"verdict":str(result.verdict),
                 "findings":len(result.changes)})
phases = summary(Path(trace))
# Validate the canonical payload after all timed phases; this also first-reads
# every remaining graph, so the detached graph's renumbering is covered.
payload_hashes = {name: snapshot_content_digest(snapshot)
                  for name, snapshot in facts.per_library_snapshots.items()}
out = {"profile":profile,"variant":variant,"load":round(load_s,2),"compare":rows,
       "phases":phases,"snapshots":payload_hashes}
print(json.dumps(out,separators=(",",":")))
