import hashlib
import json
import os
import time
from pathlib import Path

import zstandard

from abicheck.buildsource import cross_source_checks as checks
from abicheck.serialization import load_bundle_facts

profile = os.environ["PROFILE"]
os.environ["ABICHECK_CLIENT_BASELINE_PROFILE"] = profile + ".bundlefacts.zip"
facts = load_bundle_facts(Path("baseline/lazy.zip"), max_json_object_nodes=25_000_000)
compress = zstandard.ZstdCompressor().compress

for library in ("libonedal_dpc.so", "libonedal_parameters_dpc.so"):
    snapshot = facts.per_library_snapshots[library]
    started = time.process_time()
    graph = checks.resolve_l5_source_graph(snapshot, snapshot.build_source)
    decode_cpu = time.process_time() - started
    assert graph is not None
    started = time.process_time()
    node_by_id = {node.id: node for node in graph.nodes}
    exported = {edge.src for edge in graph.edges if edge.kind == "SOURCE_DECL_MAPS_TO_SYMBOL"}
    decl_to_file = checks._decl_declaring_files(graph)
    proof = {}
    semantic_edges = 0
    for edge in graph.edges:
        if edge.kind not in checks._DEPENDENCY_EDGE_KINDS:
            continue
        semantic_edges += 1
        if not checks._is_public_decl(edge.src, node_by_id, exported):
            continue
        if not checks._is_internal_decl(edge.dst, node_by_id, exported, decl_to_file):
            continue
        key = (checks._decl_label(edge.src, node_by_id), checks._decl_label(edge.dst, node_by_id))
        if key not in proof:
            proof[key] = (checks._internal_decl_file(edge.dst, node_by_id, decl_to_file), edge.kind)
    assert semantic_edges
    rows = [(*key, *value) for key, value in sorted(proof.items())]
    build_cpu = time.process_time() - started
    raw = json.dumps(rows, separators=(",", ":")).encode()
    payload = compress(raw)
    changed = frozenset(
        path for *_, path, _ in rows if path
    )
    timings = []
    for changed_paths in (frozenset(), changed):
        cfg = checks.CrosscheckConfig(changed_paths=changed_paths)
        started = time.process_time()
        want = checks._check_public_to_internal_dependency(snapshot, cfg)
        current_cpu = time.process_time() - started
        started = time.process_time()
        got = [
            checks._public_to_internal_change(pub, internal, path, checks._path_matches(path, changed_paths), kind)
            for pub, internal, path, kind in json.loads(zstandard.ZstdDecompressor().decompress(payload))
        ]
        replay_cpu = time.process_time() - started
        assert got == want.findings, library
        assert want.status == "present"
        timings.append((round(current_cpu, 4), round(replay_cpu, 4)))
    print("::notice::" + json.dumps({
        "profile": profile, "library": library, "graph_nodes": len(graph.nodes),
        "graph_edges":len(graph.edges), "semantic_edges": semantic_edges, "proof_rows": len(rows),
        "proof_json_bytes": len(raw), "proof_zstd_bytes": len(payload), "proof_digest": hashlib.sha256(raw).hexdigest(),
        "decode_cpu": round(decode_cpu, 4), "build_cpu": round(build_cpu, 4),
        "checker_cpu_vs_replay_cpu_no_changed_paths_then_changed": timings, "findings_equal":True,
    }), flush=True)
