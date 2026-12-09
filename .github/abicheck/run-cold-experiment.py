"""Run every variant sequentially on one host with fresh app and OS caches."""
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import time

REPORT = Path("cold-results").absolute()
REPORT.mkdir(exist_ok=True)
CONTROL = ("control-a", "")
CASES = (CONTROL, ("capture", "capture"), ("parallel", "parallel"),
         ("graph", "graph"), ("combined", "capture,parallel,graph"), ("control-b", ""))
NEW_LABEL = "5e6927424baf959f4c5e674c30f3aa4d720b5357"
LIB_KEYS = ("verdict", "findings_total_count", "findings", "edge_coverage",
            "analysis_assurance", "change_inventory", "change_counts")
TOP_KEYS = ("verdict", "exit_decision", "change_inventory", "dependency_changes")


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def project(path):
    document = json.loads(path.read_text())
    libraries = {}
    for lib in document["libraries"]:
        row = {key: lib.get(key) for key in LIB_KEYS}
        row["findings"] = sorted(row["findings"] or [], key=encode)
        libraries[lib["library"]] = row
    assert len(libraries) == 6, (path, libraries.keys())
    return {**{key: document.get(key) for key in TOP_KEYS}, "libraries": libraries}


def peak_tree(root):
    ps = subprocess.check_output(["ps", "-eo", "pid=,ppid=,rss="], text=True)
    children = defaultdict(list)
    rss = {}
    for line in ps.splitlines():
        pid, parent, size = map(int, line.split())
        children[parent].append(pid)
        rss[pid] = size
    total = 0
    found = [root]
    for pid in found:
        total += rss.get(pid, 0)
        found.extend(children.get(pid, []))
    return total


def timings(trace):
    by_stage = defaultdict(list)
    rows = [json.loads(line) for line in trace.read_text().splitlines()]
    for row in rows:
        by_stage[row["stage"]].append(row)
    groups = {
        key: dict(n=len(rows), wall=round(sum(row.get("wall", 0) for row in rows), 3),
                  cpu=round(sum(row.get("cpu", 0) for row in rows), 3))
        for key, rows in sorted(by_stage.items())
    }
    groups["hit_by_library"] = {
        library: sum(row["hit"] for row in by_stage["snapshot_lookup"] if row["member"] == library)
        for library in sorted({row["member"] for row in by_stage["snapshot_lookup"]})
    }
    groups["candidate_key_matches"] = {
        library: sum(len(pids) > 1 for pids in keys.values())
        for library, keys in _snapshot_keys(by_stage["snapshot_lookup"]).items()
    }
    groups["members"] = [
        {k: row[k] for k in ("member", "pid", "start", "wall")}
        for row in by_stage["member_total"]
    ]
    groups["dumps_by_library"] = Counter(
        row["member"] for row in by_stage["live_dump"]
    )
    groups["graph_stacks"] = Counter(
        " → ".join(row["caller"][:9]) for row in by_stage["graph_decode"]
    )
    groups["missing_deps"] = Counter(
        row["member"] + " " + " → ".join(row["caller"][:8])
        for row in by_stage["missing_dependency_manifest"]
    )
    groups["publish"] = Counter(
        row["member"] + " " + str((row["deps"], row["finisher"], row["files"], row["trees"]))
        for row in by_stage["publish_snapshot"]
    )
    return groups


def _snapshot_keys(rows):
    members = defaultdict(lambda: defaultdict(set))
    for row in rows:
        if row["member"] and row["key"]:
            members[row["member"]][(row["tier"], row["key"])].add(row["pid"])
    return members


def run(case, features):
    results = REPORT / case
    results.mkdir()
    cache = Path(os.environ["RUNNER_TEMP"]) / "abicheck-cold" / case
    cache.mkdir(parents=True)
    for subdirectory in ("home", "xdg", "snapshots", "tmp", "slots"):
        (cache / subdirectory).mkdir()
        assert not list((cache / subdirectory).iterdir())
    env = dict(os.environ, ABIX=features, ABIX_TRACE=str(results / "events.jsonl"),
               ABIX_SLOT_DIR=str(cache / "slots"), ABIX_SLOTS="3",
               HOME=str(cache / "home"), XDG_CACHE_HOME=str(cache / "xdg"),
               TMPDIR=str(cache / "tmp"), ABICHECK_TEMPORARY_SNAPSHOT_DIR=str(cache / "snapshots"))
    # GitHub-hosted job VM. Dropping the page cache before *every* case keeps
    # the reads of the same SDK and baseline cold too.
    subprocess.run(["sudo", "sh", "-c", "sync && echo 3 > /proc/sys/vm/drop_caches"], check=True)
    command = [sys.executable, "-I", "-m", "abicheck", "compare-clients", "candidate/daal/latest",
               ".github/abicheck/release-clients.yml", "--reports", str(results), "--jobs", "2",
               "--policy", ".github/abicheck/policy.yaml", "--new-label", NEW_LABEL]
    print(f"Starting {case}", flush=True)
    with (results / "cli.log").open("wb") as log:
        peak = 0
        start = time.monotonic()
        with subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT) as task:
            while task.poll() is None:
                peak = max(peak, peak_tree(task.pid))
                time.sleep(0.2)
            elapsed = time.monotonic() - start
            code = task.returncode
    paths = sorted(results.glob("*.json"))
    summary = {"case": case, "seconds": round(elapsed, 2), "peak_rss_mib": round(peak/1024),
               "exit": code, "profiles": [p.name for p in paths]}
    if paths and len(paths) == 2 and (results / "events.jsonl").stat().st_size:
        summary["timings"] = timings(results / "events.jsonl")
        summary["digest"] = {path.name: digest(project(path)) for path in paths}
    (results / "measurement.json").write_text(json.dumps(summary, indent=2))
    notice = dict(summary)
    notice["timings"] = {k: v for k, v in summary.get("timings", {}).items() if k != "members"}
    if "timings" in notice:
        for group in ("members", "graph_stacks", "missing_deps", "publish"):
            extra = notice["timings"].pop(group, ())
            if group == "members":
                continue
            for key, value in dict(extra).items():
                print("::notice::" + encode({"variant": case, "trace": group,
                                            "stack": key, "count": value}), flush=True)
    print("::notice::" + encode(notice), flush=True)
    if code or len(paths) != 2:
        print("\n".join((results / "cli.log").read_text(errors="replace").splitlines()[-20:]), flush=True)
    shutil.rmtree(cache)
    return summary


def check(cases):
    by_case = {row["case"]: row for row in cases}
    valid_controls = [row["seconds"] for row in cases
                      if row["case"].startswith("control-") and row.get("digest") and row["exit"] == 0]
    control = by_case["control-a"]
    comparisons = []
    for row in cases:
        key = row["case"]
        matches = bool(row.get("digest") and row.get("digest") == control.get("digest"))
        diffs = []
        if row.get("digest") and not matches and control.get("digest"):
            for profile in row["digest"]:
                left = project(REPORT / "control-a" / profile)
                right = project(REPORT / key / profile)
                for lib, values in left.pop("libraries").items():
                    right_values = right["libraries"].get(lib, {})
                    for field, value in values.items():
                        if value != right_values.get(field):
                            diffs.append((profile, lib, field))
                right.pop("libraries")
                for field, value in left.items():
                    if value != right.get(field):
                        diffs.append((profile, None, field))
        comparisons.append({"case": key, "seconds": row["seconds"], "rss_mib": row["peak_rss_mib"],
                            "exit": row["exit"], "parity": matches, "differing_fields": diffs,
                            "seconds_saved": round(statistics.mean(valid_controls)-row["seconds"], 2) if valid_controls else None})
    report = {"controls": valid_controls, "comparisons": comparisons}
    (REPORT / "comparison.json").write_text(json.dumps(report, indent=2))
    print("::notice::" + encode(report), flush=True)
    return all(row["parity"] and row["exit"] == 0 for row in comparisons)


if __name__ == "__main__":
    print(f"Host {os.uname().nodename} CPUs {len(os.sched_getaffinity(0))}", flush=True)
    cases = [run("control-a", "graph"), run("fixed", "graph,sycl-cache")]
    expected = ("libonedal_dpc.so", "libonedal_parameters_dpc.so")
    reuse = {
        name: [r.get("timings", {}).get("dumps_by_library", {}).get(name, 0) for r in cases]
        for name in expected
    }
    print("::notice::" + encode({"sycl_extractions_by_library_before_after": reuse}), flush=True)
    matches = check(cases)
    raise SystemExit(0 if matches and all(x == [2, 1] for x in reuse.values()) else 1)
