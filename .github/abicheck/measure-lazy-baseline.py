import hashlib
import json
import os
import resource
import sys
import time
from pathlib import Path

from abicheck.serialization import load_bundle_facts
from abicheck.storage.bundle_archive import BundleArchiveReader

mode, profile = sys.argv[1:]
root = Path("baseline")
member = f"{profile}.bundlefacts.zip"
stored = BundleArchiveReader.read_stored_blob
reads = read_bytes = 0

def observe(self, digest, **kwargs):
    global reads, read_bytes
    data = stored(self, digest, **kwargs)
    reads += 1
    read_bytes += len(data)
    return data

BundleArchiveReader.read_stored_blob = observe
start = time.perf_counter()
if mode == "before":
    from abicheck.storage.client_baseline_archive import stage_client_baseline

    shared = root / "shared-release-baseline.zip"
    path = root / "staged.zip"
    path.unlink(missing_ok=True)
    with BundleArchiveReader.open(shared) as reader:
        stage_client_baseline(reader, shared, member, path)
else:
    os.environ["ABICHECK_CLIENT_BASELINE_PROFILE"] = member
    path = root / "lazy.zip"

facts = load_bundle_facts(path, max_json_object_nodes=25_000_000)
print(json.dumps({
    "mode": mode, "profile": profile, "phase": "load",
    "seconds": round(time.perf_counter() - start, 3),
    "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    "blob_reads": reads, "compressed_bytes_read": read_bytes,
    "libraries": sorted(facts.per_library_snapshots),
}), flush=True)
hashes = {}
for name, snap in facts.per_library_snapshots.items():
    graph = snap.surface_graph
    hashes[name] = None if graph is None else hashlib.sha256(
        json.dumps(graph.to_dict(), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
print(json.dumps({
    "mode": mode, "profile": profile, "phase": "forced_graphs",
    "seconds": round(time.perf_counter() - start, 3),
    "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    "blob_reads": reads, "compressed_bytes_read": read_bytes,
    "graphs": hashes,
}), flush=True)
