import sys
from pathlib import Path

root = Path(sys.argv[1]) / "abicheck"


def replace(name, before, after, *, count=1):
    path = root / name
    source = path.read_text()
    assert source.count(before) == count, (name, before)
    path.write_text(source.replace(before, after))


(root / "_performance_experiment.py").write_text('''
import inspect
import json
import os
import time
from functools import wraps
from types import SimpleNamespace

FEATURES = set(os.environ.get("ABIX", "").split(","))
OUTPUT = os.environ.get("ABIX_TRACE")

def event(row):
    if OUTPUT:
        with open(OUTPUT, "a") as stream:
            stream.write(json.dumps({"pid":os.getpid(), **row}) + "\\n")

def phase(name, *, graph=False):
    def decorate(f):
        @wraps(f)
        def measured(*args, **kwargs):
            if not OUTPUT:
                return f(*args, **kwargs)
            t = time.perf_counter()
            cpu = time.process_time()
            try:
                return f(*args, **kwargs)
            finally:
                row = {"stage": name, "wall": time.perf_counter()-t, "cpu": time.process_time()-cpu}
                if graph:
                    row["caller"] = "/".join(
                        frame.function for frame in inspect.stack(context=0)[1:25])
                event(row)
        return measured
    return decorate

def graph_summary(raw):
    if raw.get("encoding") != "table-v1" and not isinstance(raw.get("nodes"), dict):
        return None
    nodes = raw.get("nodes", {}).get("id", [])
    return {
        "nodes": bool(nodes),
        **{k: raw.get(k, {}) for k in ("extractor_passes", "narrowed_passes",
                                     "narrowed_scope", "degraded_passes")}
    }

def graph_for_metadata(snap, fallback):
    pack = snap.build_source
    data = getattr(snap, "_experiment_graph_metadata", None)
    if "graph" not in FEATURES or data is None or pack is not None:
        return fallback(snap, pack)
    return SimpleNamespace(
        nodes=(True,) if data["nodes"] else (),
        extractor_passes=data["extractor_passes"],
        narrowed_passes=data["narrowed_passes"],
        narrowed_scope={k:frozenset(v) for k,v in data["narrowed_scope"].items()},
        degraded_passes=data["degraded_passes"],
    )
''')

replace("storage/client_baseline_graph.py",
        '    graph = json.dumps(section["payload"], separators=(",", ":")).encode("ascii")',
        '''    from .._performance_experiment import graph_summary

    summary = graph_summary(section["payload"]["surface_graph"])
    graph = json.dumps(section["payload"], separators=(",", ":")).encode("ascii")''')
replace("storage/client_baseline_graph.py",
        '_GRAPH_REF: [writer.put_blob(graph), size],',
        '_GRAPH_REF: [writer.put_blob(graph), size, summary],')
replace("storage/client_baseline_graph.py", "or len(ref) != 2", "or len(ref) not in (2, 3)")
replace("storage/client_baseline_graph.py",
        '    sections[GRAPH_SECTION_KIND] = DeferredGraphSection(header, load)',
        '''    section = DeferredGraphSection(header, load)
    section.experiment_metadata = ref[2] if len(ref) == 3 else None
    sections[GRAPH_SECTION_KIND] = section''')
replace("storage/bundle_facts_archive.py",
        '    def _load_blob_json(raw: bytes, description: str) -> Any:',
        '''    from .._performance_experiment import FEATURES, event
    from .closure_graph_renumber import renumber_snapshot_graphs
    from .closure_identity import graph_rewrite_factory

    def _load_blob_json(raw: bytes, description: str) -> Any:''')
replace("storage/bundle_facts_archive.py",
        '''            marker_scope = (
                nullcontext()
                if json_text_may_hold_marker(raw)
                else markers_absent_from_source()
            )''',
        '''            markers_possible = json_text_may_hold_marker(raw)
            marker_scope = nullcontext() if markers_possible else markers_absent_from_source()
            graph_bytes = 0
            skip_flat_walk = False''')
replace("storage/bundle_facts_archive.py",
        '''                    if graph_bytes:
                        # The byte proof only covered the inline part.
                        marker_scope = nullcontext()
                with marker_scope:
                    snap = _load_snapshot_dict(blob, f"blob for library {name!r}")''',
        '''                    if graph_bytes:
                        skip_flat_walk = "closure" in FEATURES and not markers_possible
                        if not skip_flat_walk:
                            marker_scope = nullcontext()
                    event({"stage": "closure-gate", "library": name, "inline_markers_possible": markers_possible,
                           "detached_graph": bool(graph_bytes), "skipped_flat_walk": skip_flat_walk})
                with marker_scope:
                    snap = _load_snapshot_dict(blob, f"blob for library {name!r}")
                if graph_bytes:
                    if skip_flat_walk:
                        renumber_snapshot_graphs(snap, graph_rewrite_factory({}))
                    snap._experiment_graph_metadata = getattr(blob["sections"]["graph"], "experiment_metadata", None)''')
replace("buildsource/cross_source_checks.py",
        '    sg = resolve_l5_source_graph(snapshot, snapshot.build_source)',
        '''    from .._performance_experiment import graph_for_metadata

    sg = graph_for_metadata(snapshot, resolve_l5_source_graph)''')
replace("compare/edge_query.py",
        '''    def _side(snap: AbiSnapshot) -> dict[str, object]:
        graph = resolve_l5_source_graph(snap, snap.build_source)''',
        '''    from .._performance_experiment import graph_for_metadata

    def _side(snap: AbiSnapshot) -> dict[str, object]:
        graph = graph_for_metadata(snap, resolve_l5_source_graph)''')
replace("diff_namespaces.py",
        '    old_decls = _signature_decls(old_items or [])\n    new_decls = _signature_decls(new_items or [])',
        '''    from ._performance_experiment import FEATURES

    old_decls = _signature_decls(old_items or [])
    new_decls = _signature_decls(new_items or [])
    promotion_buckets = None

    def index(items):
        buckets = {}
        for item in items:
            if item.signature is not None:
                buckets.setdefault((item.leaf, item.signature), []).append(item)
        return buckets''')
replace("diff_namespaces.py",
        '''        promoted = bool(old_exp_items) and all(
            _unique_promotion_target(
                item,
                old_items or [],
                new_items or [],''',
        '''        if old_exp_items and "namespace" in FEATURES and promotion_buckets is None:
            promotion_buckets = index(old_items or []), index(new_items or [])
        promoted = bool(old_exp_items) and all(
            _unique_promotion_target(
                item,
                promotion_buckets[0].get((item.leaf, item.signature), []) if promotion_buckets else old_items or [],
                promotion_buckets[1].get((item.leaf, item.signature), []) if promotion_buckets else new_items or [],''')

for filename, declaration, stage in (
    ("storage/bundle_facts_archive.py", "def read_bundle_facts_archive(", "baseline_load"),
    ("storage/snapshot_load_normalization.py", "def normalize_and_renumber_closure_identities_on_load(", "closure"),
    ("checker.py", "def compare(", "compare"),
    ("frontends/cli/commands/compare_bundle_facts.py", "def _render(", "report_render"),
    ("workflows/compare/order_proof.py", "def resolve_against_stored_order(", "sdk_capture"),
    ("diff_namespaces.py", "def _findings_for(", "namespace"),
    ("compare/edge_query.py", "def edge_coverage_report(", "edge_coverage"),
):
    path = root / filename
    source = path.read_text()
    assert source.count(declaration) == 1
    source = source.replace("from __future__ import annotations\n", "from __future__ import annotations\n\nfrom abicheck._performance_experiment import phase as _experiment_phase\n", 1)
    source = source.replace(declaration, f'@_experiment_phase("{stage}")\n{declaration}', 1)
    path.write_text(source)

replace("storage/surface_graph_codec.py",
        '    def __call__(self)',
        '    @_experiment_phase("graph_decode", graph=True)\n    def __call__(self)')
path = root / "storage/surface_graph_codec.py"
s = path.read_text()
path.write_text(s.replace("from __future__ import annotations\n", "from __future__ import annotations\n\nfrom abicheck._performance_experiment import phase as _experiment_phase\n", 1))
