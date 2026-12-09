from pathlib import Path
import shutil
import sys
import textwrap

root = Path(sys.argv[1]) / "abicheck"
here = Path(__file__).parent


def edit(name, before, after, *, count=1):
    path = root / name
    source = path.read_text()
    assert source.count(before) == count, (name, before)
    path.write_text(source.replace(before, after))


def decorate(name, declaration, phase):
    path = root / name
    source = path.read_text()
    assert source.count(declaration) == 1, (name, declaration)
    spaces = " " * (len(declaration) - len(declaration.lstrip()))
    source = source.replace("from __future__ import annotations\n", "from __future__ import annotations\n\nfrom abicheck._cold_runtime import span as _cold_span\n", 1)
    source = source.replace(declaration, spaces + f'@_cold_span("{phase}")\n' + declaration, 1)
    path.write_text(source)


shutil.copy(here / "cold_runtime.py", root / "_cold_runtime.py")
shutil.copy(here / "cold_graph.py", root / "_cold_graph.py")
for args in (
    ("storage/bundle_facts_archive.py", "def read_bundle_facts_archive(", "baseline_load"),
    ("checker.py", "def compare(", "compare"),
    ("workflows/compare/order_proof.py", "def resolve_against_stored_order(", "sdk_capture"),
    ("storage/surface_graph_codec.py", "    def __call__(self)", "graph_decode"),
    ("dumper_clang_errors.py", "def run_clang_to_ast_file(", "clang_command"),
    ("extract/headers/castxml/probe.py", "def run_castxml(", "castxml_command"),
    ("workflows/dump/native.py", "def extract_elf(", "elf_dump"),
    ("workflows/dump/elf_fallback.py", "def _try_dwarf_snapshot(", "dwarf_assembly"),
    ("buildsource/l5_ast_pass.py", "def run_l5_ast_pass(", "l5_graph"),
    ("workflows/dump/cache/store.py", "def _write_entry(", "snapshot_write"),
    ("workflows/dump/cache/api.py", "def _cache_key_for(", "snapshot_key"),
    ("workflows/dump/cache/api.py", "    def _dump_uncached()", "live_dump"),
):
    decorate(*args)

api = "workflows/dump/cache/api.py"
edit(api, "def cached_run_dump(", """from abicheck._cold_runtime import CACHEABLE as _cold_cacheable, candidate_cache as _cold_cache

@_cold_cache
def cached_run_dump(""")
edit(api, "_write_enabled()", "(_cold_cacheable.get() and _write_enabled())", count=3)
edit(api, "final_key = _cache_key_for(req) if initial_key else", "final_key = _cache_key_for(req) if initial_key and _cold_cacheable.get() else")
edit("workflows/dump/cache/store.py", "def _lookup_key(", """from abicheck._cold_runtime import trace_lookup as _trace_lookup

@_trace_lookup
def _lookup_key(""")

pack = "storage/client_baseline_archive.py"
edit(pack, "graph_size = detach_graph(document, writer)", """graph_size = detach_graph(document, writer)
                if graph_size:
                    from .._cold_graph import prepare_projection

                    projection = prepare_projection(raw, writer)
                    if projection is not None:
                        document["sections"]["graph"]["client_baseline_graph"].append(projection)""")
edit("storage/client_baseline_graph.py", "or len(ref) != 2", "or len(ref) not in (2, 3)")
edit("storage/client_baseline_graph.py",
     "    sections[GRAPH_SECTION_KIND] = DeferredGraphSection(header, load)",
     """    section = DeferredGraphSection(header, load)
    section.experiment_projection = ref[2] if len(ref) == 3 else None
    sections[GRAPH_SECTION_KIND] = section""")
edit("storage/bundle_facts_archive.py",
     '''                    snap = _load_snapshot_dict(blob, f"blob for library {name!r}")''',
     '''                    snap = _load_snapshot_dict(blob, f"blob for library {name!r}")
                if detached_graphs:
                    from .._cold_graph import attach

                    section = blob.get("sections", {}).get("graph")
                    attach(snap, path, getattr(section, "experiment_projection", None))''')
edit("model/graph_identity.py", '    graph = getattr(snapshot, "surface_graph", None)',
     '''    from .._cold_graph import load_projection

    projection = load_projection(snapshot, "ids")
    if projection is not None:
        return projection
    graph = getattr(snapshot, "surface_graph", None)''')
edit("compare/edge_query.py",
     "        graph = resolve_l5_source_graph(snap, snap.build_source)",
     """        from .._cold_graph import resolve_summary

        graph = resolve_summary(snap, resolve_l5_source_graph)""")
cross = "buildsource/cross_source_checks.py"
edit(cross, "    sg = resolve_l5_source_graph(snapshot, snapshot.build_source)",
     """    from .._cold_graph import resolve_summary

    sg = resolve_summary(snapshot, resolve_l5_source_graph)""")
edit(cross, """    providers = [PROVIDER_SOURCE_INDEX]
    graph = resolve_l5_source_graph(snapshot, snapshot.build_source)
    if graph is None:""", """    from types import SimpleNamespace
    from .._cold_graph import dependency_check, load_projection

    projected = dependency_check(snapshot, cfg)
    if projected is not None:
        return projected
    providers = [PROVIDER_SOURCE_INDEX]
    data = load_projection(snapshot, "summary")
    graph = (
        SimpleNamespace(edges=()) if data is not None
        else resolve_l5_source_graph(snapshot, snapshot.build_source)
    )
    if graph is None:""")

# The experiment keeps the normal ordered reducer and records each worker's
# result under that member. A shared rank and cross-process slots bound fan-out.
side = root / "bundle_side_input.py"
source = side.read_text()
marker = "    with ast_acquisition_scope(), member_pass_scope(matched_keys):\n"
begin = source.index(marker)
end = source.index("    # *old_facts* is already loaded", begin)
body = source[begin:end].split("\n", 2)[2].rstrip()
body = textwrap.indent(textwrap.dedent(body), " " * 8)
body = body.replace("\n            continue\n", "\n            return\n")
body = body.replace("        compared.append(key)\n        per_library_results.append(diff)", "        diff_by_key[key] = diff")
assert "continue" not in "\n".join(row for row in body.splitlines() if row.strip() == "continue")
source = source[:begin] + '''    from concurrent.futures import ThreadPoolExecutor
    from contextlib import nullcontext
    from contextvars import copy_context
    from ._cold_runtime import FEATURES, member_scope, slot, span

    slots = "parallel" in FEATURES
    diff_by_key = {}

    @span("member_total")
    def compare_member(key, old_snapshot):
''' + body + '''

    def scheduled(item):
        key, old_snapshot = item
        with member_scope(key), (slot() if slots else nullcontext()):
            compare_member(key, old_snapshot)

    original = list(old_facts.per_library_snapshots.items())
    with ast_acquisition_scope(), member_pass_scope(matched_keys):
        if slots:
            ranked = sorted(original, key=lambda row: ("_dpc.so" not in row[0], row[0]))
            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = [executor.submit(copy_context().run, scheduled, item) for item in ranked]
                for future in futures:
                    future.result()
        else:
            for item in original:
                scheduled(item)
    for key, _ in original:
        if key in diff_by_key:
            compared.append(key)
            per_library_results.append(diff_by_key[key])

''' + source[end:]
side.write_text(source)

edit("storage/surface_graph_codec.py", '    @_cold_span("graph_decode")',
     '''    @_cold_span("graph_decode", caller=True)''')
edit("extract/cache_dep_manifest.py", '    with _LOCK:\n        if _ACTIVE[0]:\n            _JOURNAL.append(manifest)',
     '''    from abicheck._cold_runtime import event, caller_stack
    with _LOCK:
        if _ACTIVE[0]:
            _JOURNAL.append(manifest)
            if manifest is None:
                event("missing_dependency_manifest", caller=caller_stack())''')
edit(api, '    deps = parses.manifest() if initial_key else None',
     '''    deps = parses.manifest() if initial_key else None
    from abicheck._cold_runtime import event
    event("publish_snapshot", deps=deps is not None, finisher=finisher is not None,
          unreadable_debug=unreadable_debug, files=len(deps.files) if deps else 0,
          trees=len(deps.trees) if deps else 0)''')
edit(api, '    if not cache_dep_manifest.verify(deps):',
     '''    deps_valid = cache_dep_manifest.verify(deps)
    event("publish_key", stable=bool(initial_key and initial_key == final_key),
          deps_valid=deps_valid)
    if not deps_valid:''')

import subprocess

subprocess.run(
    ["git", "apply", str((here / "sycl-host-builtin.patch").resolve())],
    cwd=root.parent,
    check=True,
)
subprocess.run(
    ["git", "apply", str((here / "sycl-host-depfile.patch").resolve())],
    cwd=root.parent,
    check=True,
)
edit(
    "extract/headers/clang/backend.py",
    '    builtin_abi = probe_builtin_abi(clang_bin, options)',
    """    from ...._cold_runtime import FEATURES
    builtin_abi = probe_builtin_abi(clang_bin, options)""",
)
edit(
    "extract/headers/clang/backend.py",
    'frontend_context == "host" and dpcpp_rejects_c_probe(clang_bin, options)',
    '"sycl-cache" in FEATURES and frontend_context == "host" and dpcpp_rejects_c_probe(clang_bin, options)',
)
