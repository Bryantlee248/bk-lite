"""GC for stale opspilot-run-* temp workspaces (TTL + capacity cap).

Normal path: PythonSandbox.close() removes the per-run workspace.
Crash or cleanup failure leaves dirs in temp dir; sweep on workspace creation.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

from apps.core.logger import opspilot_logger as logger

WORKSPACE_PREFIX = "opspilot-run-"
TTL_ENV = "OPSPILOT_SANDBOX_WORKSPACE_TTL_SECONDS"
MAX_BYTES_ENV = "OPSPILOT_SANDBOX_WORKSPACE_MAX_BYTES"
INTERVAL_ENV = "OPSPILOT_SANDBOX_WORKSPACE_GC_INTERVAL_SECONDS"

DEFAULT_TTL_SECONDS = 6 * 3600
DEFAULT_MAX_TOTAL_BYTES = 512 * 1024 * 1024
DEFAULT_MIN_AGE_SECONDS = 600
DEFAULT_INTERVAL_SECONDS = 300

_ACTIVE_ROOTS = set()
_ACTIVE_LOCK = threading.Lock()
_SWEEP_LOCK = threading.Lock()
_last_sweep_at = 0.0


def _env_int(name, default):
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def register_active_root(path):
    with _ACTIVE_LOCK:
        _ACTIVE_ROOTS.add(str(path))


def unregister_active_root(path):
    with _ACTIVE_LOCK:
        _ACTIVE_ROOTS.discard(str(path))


def active_roots_snapshot():
    with _ACTIVE_LOCK:
        return set(_ACTIVE_ROOTS)


def _dir_size(path):
    total = 0
    for root, _dirs, files in os.walk(path, onerror=lambda _exc: None):
        for name in files:
            try:
                total += (Path(root) / name).lstat().st_size
            except OSError:
                continue
    return total


def _candidate_dirs(base_dir):
    found = []
    try:
        entries = list(os.scandir(base_dir))
    except OSError:
        return found
    for entry in entries:
        if not entry.name.startswith(WORKSPACE_PREFIX):
            continue
        try:
            if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                continue
            path = Path(entry.path)
            mtime = entry.stat(follow_symlinks=False).st_mtime
        except OSError:
            continue
        found.append((path, mtime, _dir_size(path)))
    return found


def cleanup_stale_workspaces(
    base_dir=None,
    now=None,
    ttl_seconds=None,
    max_total_bytes=None,
    min_age_seconds=DEFAULT_MIN_AGE_SECONDS,
    active_roots=None,
):
    """Remove leftover workspaces past TTL or over capacity; return counts."""
    base = Path(base_dir) if base_dir is not None else Path(tempfile.gettempdir())
    current = time.time() if now is None else float(now)
    ttl = DEFAULT_TTL_SECONDS if ttl_seconds is None else max(1, int(ttl_seconds))
    cap = DEFAULT_MAX_TOTAL_BYTES if max_total_bytes is None else max(0, int(max_total_bytes))
    if active_roots is None:
        protected = active_roots_snapshot()
    else:
        protected = {str(item) for item in active_roots}

    removed_dirs = 0
    removed_bytes = 0
    remaining = []
    for path, mtime, size in _candidate_dirs(base):
        if str(path) in protected:
            remaining.append((path, mtime, size))
            continue
        if current - mtime >= ttl:
            try:
                shutil.rmtree(path)
            except OSError:
                remaining.append((path, mtime, size))
                continue
            removed_dirs += 1
            removed_bytes += size
            continue
        remaining.append((path, mtime, size))

    total = sum(size for _path, _mtime, size in remaining)
    if cap > 0 and total > cap:
        survivors = []
        for path, mtime, size in sorted(remaining, key=lambda item: item[1]):
            if total <= cap or str(path) in protected or current - mtime < min_age_seconds:
                survivors.append((path, mtime, size))
                continue
            try:
                shutil.rmtree(path)
            except OSError:
                survivors.append((path, mtime, size))
                continue
            removed_dirs += 1
            removed_bytes += size
            total -= size
        remaining = survivors

    return {"removed_dirs": removed_dirs, "removed_bytes": removed_bytes, "kept_dirs": len(remaining)}


def maybe_cleanup_stale_workspaces():
    """Throttled opportunistic sweep; never raises to workspace creation."""
    global _last_sweep_at
    interval = _env_int(INTERVAL_ENV, DEFAULT_INTERVAL_SECONDS)
    now = time.monotonic()
    if now - _last_sweep_at < interval:
        return
    if not _SWEEP_LOCK.acquire(blocking=False):
        return
    try:
        if now - _last_sweep_at < interval:
            return
        _last_sweep_at = now
        result = cleanup_stale_workspaces(
            ttl_seconds=_env_int(TTL_ENV, DEFAULT_TTL_SECONDS),
            max_total_bytes=_env_int(MAX_BYTES_ENV, DEFAULT_MAX_TOTAL_BYTES),
        )
        if result["removed_dirs"]:
            logger.info(
                "event=python_sandbox_workspace_gc removed_dirs=%s removed_bytes=%s kept_dirs=%s",
                result["removed_dirs"],
                result["removed_bytes"],
                result["kept_dirs"],
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("event=python_sandbox_workspace_gc_failed error_type=%s", type(exc).__name__)
    finally:
        _SWEEP_LOCK.release()
