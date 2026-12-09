import copy
import json
import os
import time
from pathlib import Path
from statistics import median
from types import SimpleNamespace

from abicheck.buildsource import cross_source_checks as checks
from abicheck.checker import compare
from abicheck.serialization import load_bundle_facts

profile = os.environ["PROFILE"]
os.environ["ABICHECK_CLIENT_BASELINE_PROFILE"] = profile + ".bundlefacts.zip"
facts = load_bundle_facts(Path("baseline/lazy.zip"), max_json_object_nodes=25_000_000)
original_check = checks._check_private_header_leak
original_resolve = checks.resolve_l5_source_graph
calls = {"base": 0, "probe": 0}
mode = "base"
in_private_leak = False


def count_resolve(*args):
    if in_private_leak:
        calls[mode] += 1
    return original_resolve(*args)


def probe_check(snapshot, config):
    global in_private_leak
    in_private_leak = True
    try:
        if mode == "base":
            return original_check(snapshot, config)
        checks.resolve_l5_source_graph = lambda *_: summary
        try:
            return original_check(snapshot, config)
        finally:
            checks.resolve_l5_source_graph = count_resolve
    finally:
        in_private_leak = False


checks._check_private_header_leak = probe_check
checks.resolve_l5_source_graph = count_resolve
for name in ("libonedal_dpc.so", "libonedal_parameters_dpc.so"):
    stored = facts.per_library_snapshots[name]
    separate_copy = copy.deepcopy(stored)
    decoded = original_resolve(separate_copy, separate_copy.build_source)
    has_nodes = bool(decoded is not None and decoded.nodes)
    summary = SimpleNamespace(nodes=(True,)) if has_nodes else None
    del decoded, separate_copy
    timings = {"base": [], "probe": []}
    reference = None
    calls.update(base=0, probe=0)
    for mode in ("base", "probe"):
        old, new = copy.deepcopy(stored), copy.deepcopy(stored)
        started = time.perf_counter()
        result = compare(old, new)
        timings[mode].append(time.perf_counter() - started)
        payload = (result.verdict, result.changes, result.analysis_assurance)
        if reference is None:
            reference = payload
        else:
            assert payload == reference, name
    print("::notice::" + json.dumps({
        "profile": profile, "library": name, "verdict": str(reference[0]),
        "findings": len(reference[1]), "has_nodes": has_nodes,
        "seconds": {key: round(median(value), 2) for key, value in timings.items()},
        "graph_resolution_calls": calls,
    }), flush=True)
