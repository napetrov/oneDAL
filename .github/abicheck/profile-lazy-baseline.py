import copy
import json
import os
import signal
import time
from collections import Counter
from pathlib import Path

import abicheck
from abicheck.checker import compare
from abicheck.serialization import load_bundle_facts

source = str(Path(abicheck.__file__).parent) + "/"
profile = os.environ["PROFILE"]
os.environ["ABICHECK_CLIENT_BASELINE_PROFILE"] = profile + ".bundlefacts.zip"
stacks = Counter()


def sample(_signum, frame):
    stack = []
    while frame:
        code = frame.f_code
        if code.co_filename.startswith(source):
            stack.append((code.co_filename.removeprefix(source), code.co_name))
        if code.co_name == "measure" and frame.f_globals.get("__name__") == "__main__":
            break
        frame = frame.f_back
    stacks[tuple(stack)] += 1


def measure(name, func):
    stacks.clear()
    wall, cpu = time.perf_counter(), time.process_time()
    signal.setitimer(signal.ITIMER_REAL, .019, .019)
    try:
        result = func()
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    leaf, inclusive = Counter(), Counter()
    for stack, count in stacks.items():
        if stack:
            leaf[":".join(stack[0])] += count
            for frame in set(stack):
                inclusive[":".join(frame)] += count
    metrics = {
        "profile": profile, "stage": name,
        "wall": round(time.perf_counter() - wall, 3),
        "cpu": round(time.process_time() - cpu, 3),
        "samples": sum(stacks.values()),
        "leaf": leaf.most_common(9),
        "inclusive": inclusive.most_common(12),
    }
    if name.startswith("compare"):
        metrics.update(verdict=str(result.verdict), findings=len(result.changes))
        if str(result.verdict) != "NO_CHANGE":
            raise RuntimeError(metrics)
    print("::notice::" + json.dumps(metrics, separators=(",", ":")), flush=True)
    return result


signal.signal(signal.SIGALRM, sample)
facts = measure("load", lambda: load_bundle_facts(
    Path("baseline/lazy.zip"), max_json_object_nodes=25_000_000,
))
for name in ("libonedal_dpc.so", "libonedal_parameters_dpc.so"):
    old = facts.per_library_snapshots[name]
    new = measure("copy " + name, lambda: copy.deepcopy(old))
    measure("compare " + name, lambda: compare(old, new))
