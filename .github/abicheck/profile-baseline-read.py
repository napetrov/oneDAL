import json
import logging
import resource
import sys
import time
from pathlib import Path

from abicheck.serialization import load_bundle_facts

logging.disable(logging.CRITICAL)
path = Path(sys.argv[1])

def record(start, **metrics):
    print(json.dumps({
        "seconds": time.perf_counter() - start,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        **metrics,
    }), flush=True)

start = time.perf_counter()
facts = load_bundle_facts(path, max_json_object_nodes=25_000_000)
record(start, stage="baseline_load", archive_bytes=path.stat().st_size,
       members=sorted(facts.per_library_snapshots))
for name in ("libonedal_dpc.so", "libonedal_parameters_dpc.so"):
    start = time.perf_counter()
    graph = facts.per_library_snapshots[name].surface_graph
    record(start, stage=name, graph_id=graph.graph_id, nodes=len(graph.nodes),
           edges=len(graph.edges))
