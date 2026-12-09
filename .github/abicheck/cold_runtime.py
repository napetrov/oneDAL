"""Temporary instrumentation and feature switches for the oneDAL cold benchmark."""
from __future__ import annotations

from contextlib import contextmanager
import contextvars
import fcntl
from functools import wraps
import json
import sys
import os
from pathlib import Path
import time

FEATURES = frozenset(os.environ.get("ABIX", "").split(","))
TRACE = os.environ.get("ABIX_TRACE")
MEMBER = contextvars.ContextVar("member", default="")
CACHEABLE = contextvars.ContextVar("experiment_write_cache", default=True)


def event(stage, **fields):
    if TRACE:
        row = dict(stage=stage, pid=os.getpid(), member=MEMBER.get(), **fields)
        data = (json.dumps(row, separators=(",", ":")) + "\n").encode()
        fd = os.open(TRACE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)


def caller_stack():
    frames = []
    frame = sys._getframe(2)
    while frame and len(frames) < 20:
        frames.append(f"{Path(frame.f_code.co_filename).stem}.{frame.f_code.co_name}")
        frame = frame.f_back
    return frames


def span(stage, *, caller=False):
    def wrap(fn):
        @wraps(fn)
        def timed(*args, **kwargs):
            if not TRACE:
                return fn(*args, **kwargs)
            context = {"caller": caller_stack()} if caller else {}
            start = time.monotonic()
            cpu = time.thread_time()
            try:
                return fn(*args, **kwargs)
            finally:
                event(stage, start=start, wall=time.monotonic()-start, cpu=time.thread_time()-cpu, **context)
        return timed
    return wrap


def candidate_cache(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        token = CACHEABLE.set(
            "capture" not in FEATURES or "_dpc.so" in MEMBER.get() or not MEMBER.get()
        )
        try:
            return fn(*args, **kwargs)
        finally:
            CACHEABLE.reset(token)
    return wrapped


def trace_lookup(fn):
    @wraps(fn)
    def wrapped(key, binary_path, subdir=""):
        value = fn(key, binary_path, subdir)
        event("snapshot_lookup", hit=value is not None, key=key, tier=subdir, binary=binary_path.name)
        return value
    return wrapped


@contextmanager
def member_scope(name):
    token = MEMBER.set(name)
    try:
        yield
    finally:
        MEMBER.reset(token)


@contextmanager
def slot():
    directory = Path(os.environ["ABIX_SLOT_DIR"])
    directory.mkdir(exist_ok=True)
    slots = [open(directory / f"slot-{n}", "a") for n in range(int(os.environ["ABIX_SLOTS"]))]
    start = time.monotonic()
    try:
        while True:
            for file in slots:
                try:
                    fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                event("member_queue", start=start, wall=time.monotonic()-start, cpu=0)
                yield
                return
            time.sleep(0.035)
    finally:
        for file in slots:
            file.close()
