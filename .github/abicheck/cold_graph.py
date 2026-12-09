"""Prepare the precise facts needed by the observed graph readers."""
from __future__ import annotations

from functools import partial
import json
from typing import Callable
from types import SimpleNamespace

from ._cold_runtime import FEATURES, event
from .buildsource import cross_source_checks as checks
from .model.graph_identity import header_declaration_ids
from .serialization import snapshot_from_dict
from .storage.bundle_archive import BundleArchiveReader
from .storage.canonical import owned_input


def prepare_projection(raw, writer):
    # A fresh parse protects the primary archived document from decoder edits.
    with owned_input():
        snapshot = snapshot_from_dict(json.loads(raw))
    graph = snapshot.surface_graph
    if graph is None or snapshot.build_source is not None:
        return None
    nodes = {node.id: node for node in graph.nodes}
    exported = {edge.src for edge in graph.edges if edge.kind == "SOURCE_DECL_MAPS_TO_SYMBOL"}
    files = checks._decl_declaring_files(graph)
    rows = {}
    has_deps = False
    for edge in graph.edges:
        if edge.kind not in checks._DEPENDENCY_EDGE_KINDS:
            continue
        has_deps = True
        if checks._is_public_decl(edge.src, nodes, exported) and checks._is_internal_decl(
            edge.dst, nodes, exported, files
        ):
            pair = (checks._decl_label(edge.src, nodes), checks._decl_label(edge.dst, nodes))
            if pair not in rows:
                rows[pair] = (checks._internal_decl_file(edge.dst, nodes, files), edge.kind)
    summary = {
        "nodes": bool(graph.nodes),
        **{k: getattr(graph, k) for k in ("extractor_passes", "narrowed_passes", "narrowed_scope", "degraded_passes")},
        "has_deps": has_deps,
        "rows": [(*pair, *fact) for pair, fact in sorted(rows.items())],
    }
    return {
        "summary": _write(summary, writer),
        "ids": _write(sorted(header_declaration_ids(snapshot) or ()), writer),
    }


def _write(item, writer):
    raw = json.dumps(item, sort_keys=True, separators=(",", ":"), default=sorted).encode("ascii")
    return [writer.put_blob(raw), len(raw)]


def attach(snapshot, path, metadata):
    if metadata is not None:
        snapshot._cold_projection = partial(_read, path, metadata)


def _read(path, metadata, key):
    digest, size = metadata[key]
    with BundleArchiveReader.open(path) as archive:
        return json.loads(archive.read_blob(digest, max_decoded_bytes=size))


def load_projection(snapshot, key):
    reader: Callable | None = getattr(snapshot, "_cold_projection", None)
    if "graph" not in FEATURES or reader is None or snapshot.build_source is not None:
        return None
    prior = getattr(snapshot, "_cold_projection_" + key, None)
    if prior is not None:
        return prior
    value = reader(key)
    if key == "ids":
        value = frozenset(value)
    event("projection_" + key)
    setattr(snapshot, "_cold_projection_" + key, value)
    return value


def resolve_summary(snapshot, fallback):
    data = load_projection(snapshot, "summary")
    if data is None:
        return fallback(snapshot, snapshot.build_source)
    return SimpleNamespace(
        nodes=(True,) if data["nodes"] else (),
        extractor_passes=data["extractor_passes"],
        narrowed_passes=data["narrowed_passes"],
        narrowed_scope={k: frozenset(v) for k, v in data["narrowed_scope"].items()},
        degraded_passes=data["degraded_passes"],
    )


def dependency_check(snapshot, cfg):
    data = load_projection(snapshot, "summary")
    if data is None or not data["has_deps"]:
        return None
    findings = [
        checks._public_to_internal_change(pub, internal, path, checks._path_matches(path, cfg.changed_paths), kind)
        for pub, internal, path, kind in data["rows"]
    ]
    detail = f"L5 reachability: {len(findings)} public declaration(s) depending on an internal entity"
    if cfg.changed_paths:
        detail += f" ({len(cfg.changed_paths)} changed path(s) considered)"
    return checks._CheckOutput(findings, "present", detail, [checks.PROVIDER_SOURCE_INDEX])
