import hashlib
import json
import os
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from abicheck.serialization import load_bundle_facts
from abicheck.storage.bundle_archive import BundleArchiveReader
from abicheck.workflows.client_matrix import ClientProfile, _baseline_file


def report(**facts):
    print(json.dumps(facts), flush=True)


if len(sys.argv) == 3:
    started = time.perf_counter()
    facts = load_bundle_facts(Path(sys.argv[1]), max_json_object_nodes=25_000_000)
    report(mode=sys.argv[2], load_seconds=time.perf_counter() - started,
           rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
           libraries=sorted(facts.per_library_snapshots))
    raise SystemExit(0)


def normalized(raw):
    document = json.loads(raw)
    if isinstance(document, dict) and "sections" in document:
        document["sections"] = document.pop("sections")
    return hashlib.sha256(json.dumps(document, separators=(",", ":")).encode()).hexdigest()


profile = sys.argv[1]
with tempfile.TemporaryDirectory() as temp:
    staged = {}
    for mode, file in [("legacy", "release-baseline.zip"), ("shared", "shared-release-baseline.zip")]:
        client = ClientProfile(profile, Path("baseline") / file, Path("."), f"{profile}.bundlefacts.zip")
        start = time.perf_counter()
        staged[mode] = path = _baseline_file(client, Path(temp) / mode)
        report(mode=mode, stage_seconds=time.perf_counter() - start, staged_bytes=path.stat().st_size)
        subprocess.run([sys.executable, __file__, os.fspath(path), mode], check=True)
    with BundleArchiveReader.open(staged["legacy"]) as old, BundleArchiveReader.open(staged["shared"]) as new:
        legacy, shared = old.read_manifest(), new.read_manifest()
        old_refs, new_refs = legacy.pop("library_blobs"), shared.pop("library_blobs")
        assert legacy == shared
        assert old_refs.keys() == new_refs.keys()
        for name in old_refs:
            before = old.read_blob(old_refs[name])
            after = new.read_blob(new_refs[name])
            before_hash = normalized(before)
            assert before_hash == normalized(after), name
            report(library=name, before_bytes=len(before), after_bytes=len(after), sha256=before_hash)
