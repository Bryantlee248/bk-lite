"""P1-9: large tool result auto paging + stale workspace cleanup."""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.opspilot.metis.llm.middleware.large_result_paging import (
    _PAGING_MARKER,
    LargeResultPagingMiddleware,
)
from apps.opspilot.services.python_sandbox import workspace_gc
from apps.opspilot.services.python_sandbox.result_backend import build_result_backend
from apps.opspilot.services.python_sandbox.runtime import PythonSandbox


class _Req:
    def __init__(self, messages):
        self.messages = messages

    def override(self, **kwargs):
        return _Req(kwargs.get("messages", self.messages))


def _offloaded_message(path="/large_tool_results/q1"):
    content = (
        "Tool result too large, the result of this tool call q1 was saved in the filesystem "
        f"at this path: {path}\n\n"
        "You can read the result from the filesystem by using the read_file tool, but make sure to only read part of the result at a time.\n"
    )
    return SimpleNamespace(content=content)


def _write_result(sandbox, path, lines):
    backend = build_result_backend(sandbox)
    text = "\n".join(lines)
    assert backend.write(path, text).error is None
    return backend


def test_paging_appends_first_page_and_next_offset():
    from langchain_core.messages import ToolMessage

    sandbox = PythonSandbox()
    try:
        backend = _write_result(sandbox, "/large_tool_results/q1", [f"line-{i}" for i in range(1, 101)])
        msg = ToolMessage(content=_offloaded_message().content, tool_call_id="q1", name="monitor_list_objects")
        middleware = LargeResultPagingMiddleware(backend, max_lines=10, max_chars=400)
        result = middleware.wrap_model_call(_Req([msg]), lambda req: req)
        content = result.messages[0].content
        assert _PAGING_MARKER in content
        assert "1\tline-1" in content
        assert "10\tline-10" in content
        assert "line-11" not in content
        assert "offset=10" in content
        assert "read_file" in content
    finally:
        sandbox.close()


def test_paging_marks_end_of_file_for_short_result():
    from langchain_core.messages import ToolMessage

    sandbox = PythonSandbox()
    try:
        backend = _write_result(sandbox, "/large_tool_results/q2", ["alpha", "beta", "gamma"])
        msg = ToolMessage(content=_offloaded_message("/large_tool_results/q2").content, tool_call_id="q2", name="q")
        middleware = LargeResultPagingMiddleware(backend, max_lines=10, max_chars=400)
        content = middleware.wrap_model_call(_Req([msg]), lambda req: req).messages[0].content
        assert "1\talpha" in content
        assert "3\tgamma" in content
        assert "\u5df2\u5230\u6587\u4ef6\u672b\u5c3e" in content
    finally:
        sandbox.close()


def test_paging_leaves_other_messages_untouched():
    from langchain_core.messages import ToolMessage

    sandbox = PythonSandbox()
    try:
        backend = build_result_backend(sandbox)
        plain = ToolMessage(content="small result", tool_call_id="a", name="q")
        missing = ToolMessage(
            content=_offloaded_message("/large_tool_results/missing").content,
            tool_call_id="b",
            name="q",
        )
        middleware = LargeResultPagingMiddleware(backend, max_lines=10, max_chars=400)
        result = middleware.wrap_model_call(_Req([plain, missing]), lambda req: req)
        assert result.messages[0] is plain
        assert result.messages[1] is missing
    finally:
        sandbox.close()


def test_paging_is_idempotent_when_marker_present():
    from langchain_core.messages import ToolMessage

    sandbox = PythonSandbox()
    try:
        backend = _write_result(sandbox, "/large_tool_results/q3", ["x"])
        msg = ToolMessage(
            content=_offloaded_message("/large_tool_results/q3").content + "\n\n" + _PAGING_MARKER + " already",
            tool_call_id="q3",
            name="q",
        )
        middleware = LargeResultPagingMiddleware(backend, max_lines=10, max_chars=400)
        result = middleware.wrap_model_call(_Req([msg]), lambda req: req)
        assert result.messages[0] is msg
    finally:
        sandbox.close()


def test_cleanup_removes_expired_workspaces_and_keeps_fresh(tmp_path):
    now = time.time()
    old = tmp_path / "opspilot-run-old"
    fresh = tmp_path / "opspilot-run-fresh"
    other = tmp_path / "other-dir"
    for path in (old, fresh, other):
        path.mkdir()
        (path / "f").write_text("data")
    for path, age in ((old, 10000), (fresh, 10), (other, 10000)):
        stamp = now - age
        import os

        os.utime(path, (stamp, stamp))

    result = workspace_gc.cleanup_stale_workspaces(
        base_dir=tmp_path,
        now=now,
        ttl_seconds=3600,
        max_total_bytes=0,
        active_roots=set(),
    )
    assert result["removed_dirs"] == 1
    assert not old.exists()
    assert fresh.exists()
    assert other.exists()


def test_cleanup_capacity_evicts_oldest_but_respects_min_age_and_active(tmp_path):
    import os

    now = time.time()
    dirs = {}
    for name, age in (("a", 5000), ("b", 4000), ("c", 100)):
        path = tmp_path / f"opspilot-run-{name}"
        path.mkdir()
        (path / "f").write_bytes(b"x" * 1000)
        stamp = now - age
        os.utime(path, (stamp, stamp))
        dirs[name] = path

    # cap 2500: total 3000 -> remove oldest 'a' (2000 <= 2500)
    result = workspace_gc.cleanup_stale_workspaces(
        base_dir=tmp_path,
        now=now,
        ttl_seconds=100000,
        max_total_bytes=2500,
        min_age_seconds=600,
        active_roots=set(),
    )
    assert result["removed_dirs"] == 1
    assert not dirs["a"].exists()
    assert dirs["b"].exists()
    assert dirs["c"].exists()

    # active protection: 'b' protected -> stays even if it is oldest
    dirs["a"].mkdir()
    os.utime(dirs["a"], (now - 5000, now - 5000))
    result = workspace_gc.cleanup_stale_workspaces(
        base_dir=tmp_path,
        now=now,
        ttl_seconds=100000,
        max_total_bytes=1000,
        min_age_seconds=600,
        active_roots={str(dirs["b"])},
    )
    assert dirs["b"].exists()
    assert not dirs["a"].exists()
    assert dirs["c"].exists()


def test_maybe_cleanup_is_throttled_and_sweeps_stale_dir(tmp_path, monkeypatch):
    import os

    stale = tmp_path / "opspilot-run-stale"
    stale.mkdir()
    (stale / "f").write_text("x")
    old = time.time() - 10000
    os.utime(stale, (old, old))

    monkeypatch.setattr(workspace_gc.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(workspace_gc, "_last_sweep_at", 0.0)
    monkeypatch.setenv(workspace_gc.INTERVAL_ENV, "300")
    monkeypatch.setenv(workspace_gc.TTL_ENV, "3600")
    monkeypatch.setenv(workspace_gc.MAX_BYTES_ENV, "999999999")
    workspace_gc.maybe_cleanup_stale_workspaces()
    assert not stale.exists()


def test_python_sandbox_registers_active_root_and_cleans_on_close():
    sandbox = PythonSandbox()
    root = sandbox.workspace
    assert root in workspace_gc.active_roots_snapshot()
    target = Path(root) / "large_tool_results" / "q1"
    target.parent.mkdir(exist_ok=True)
    target.write_text("payload")
    sandbox.close()
    assert not Path(root).exists()
    assert root not in workspace_gc.active_roots_snapshot()
