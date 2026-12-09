import json
import os
from collections import Counter
from pathlib import Path

from abicheck.model.source_graph import DEPENDENCY_EDGE_KINDS
from abicheck.storage.bundle_archive import BundleArchiveReader

profile = os.environ["PROFILE"]
p = Path("profiles") / (profile + ".bundlefacts.zip")
edge_kinds = DEPENDENCY_EDGE_KINDS | {"SOURCE_DECLARES", "SOURCE_DECL_MAPS_TO_SYMBOL"}
with BundleArchiveReader.open(p) as reader:
    manifests = reader.read_manifest()["library_blobs"]
    for library in ("libonedal_dpc.so", "libonedal_parameters_dpc.so"):
        raw = reader.read_blob(manifests[library])
        document = json.loads(raw)
        graph = document["sections"]["graph"]["payload"]["surface_graph"]
        table = graph["strings"]
        edges = graph["edges"]
        total = len(edges["kind"])
        nodes = set()
        counts = Counter()
        for kind, src, dst in zip(edges["kind"],edges["src"],edges["dst"]):
            label = table[kind]
            if label not in edge_kinds:
                continue
            counts[label] += 1
            nodes.update((src,dst))
        result = {"profile":profile,"library":library,"nodes":len(graph["nodes"]["id"]),
                  "edges":total,"dependency_check_edges":sum(counts.values()),
                  "dependency_check_endpoints":len(nodes),"retained_kinds":counts}
        print("::notice::"+json.dumps(result,separators=(",",":")),flush=True)
