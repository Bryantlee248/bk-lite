"""给被转存的大工具结果自动带出首页，减少模型额外 read_file 往返。

大结果超过阈值后由 deepagents FilesystemMiddleware 写入
``/large_tool_results/<tool_call_id>``，原消息只剩头尾 5 行预览与读取指引。
小上下文模型常需多轮 read_file 才拿到关键行，每轮都是一次模型调用。
这里在模型请求阶段（不改 state）为这类 ToolMessage 追加首页（带行号），
并给出下一页的 offset 与 grep 检索指引。
"""

from __future__ import annotations

import re
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage

_RESULT_PATH_RE = re.compile(r"saved in the filesystem at this path: (/large_tool_results/[^\s]+)")
_PAGING_MARKER = "【大结果首页】"
_DEFAULT_MAX_LINES = 40
_DEFAULT_MAX_CHARS = 3000
_MAX_LINE_LENGTH = 1000


def _read_page(backend: Any, file_path: str, *, max_lines: int, max_chars: int) -> tuple[list[str], bool]:
    """读取首页并截断到字符预算，返回 (带行号的页内容行, 是否还有后续)。"""
    result = backend.read(file_path, offset=0, limit=max_lines + 1)
    if getattr(result, "error", None) or not getattr(result, "file_data", None):
        return [], False
    raw = str(result.file_data.get("content") or "")
    lines = raw.splitlines()
    has_more = len(lines) > max_lines
    lines = lines[:max_lines]
    kept: list[str] = []
    used = 0
    for line in lines:
        clipped = line if len(line) <= _MAX_LINE_LENGTH else line[:_MAX_LINE_LENGTH]
        cost = len(clipped) + 1
        if kept and used + cost > max_chars:
            break
        kept.append(clipped)
        used += cost
    if len(kept) < len(lines):
        has_more = True
    numbered = [f"{index}\t{line}" for index, line in enumerate(kept, start=1)]
    return numbered, has_more


def _build_paging_note(file_path: str, page_lines: list[str], has_more: bool, *, max_lines: int, max_chars: int) -> str:
    read_lines = len(page_lines)
    note = (
        f"{_PAGING_MARKER}已自动读取 {file_path} 的前 {read_lines} 行（行号从 1 开始）。"
        f"若信息不足，用 read_file(file_path=\"{file_path}\", offset={read_lines}, limit={max_lines}) 继续读取，"
        f"或用 grep(path=\"{file_path}\", pattern=\"关键字\", output_mode=\"content\") 检索；不要重新执行原业务工具。"
    )
    if page_lines:
        body = "\n".join(page_lines)
        if len(body) > max_chars:
            body = body[:max_chars]
        note += "\n" + body
    if not has_more:
        note += "\n（已到文件末尾）"
    return note


def _augment_message(message: ToolMessage, backend: Any, *, max_lines: int, max_chars: int) -> ToolMessage:
    content = message.content
    if not isinstance(content, str) or _PAGING_MARKER in content:
        return message
    match = _RESULT_PATH_RE.search(content)
    if not match:
        return message
    file_path = match.group(1)
    page_lines, has_more = _read_page(backend, file_path, max_lines=max_lines, max_chars=max_chars)
    if not page_lines:
        return message
    note = _build_paging_note(file_path, page_lines, has_more, max_lines=max_lines, max_chars=max_chars)
    return message.model_copy(update={"content": content.rstrip() + "\n\n" + note})


class LargeResultPagingMiddleware(AgentMiddleware):
    """模型请求前，为转存的大结果工具消息补充自动首页与分页指引。"""

    def __init__(self, backend: Any = None, *, max_lines: int = _DEFAULT_MAX_LINES, max_chars: int = _DEFAULT_MAX_CHARS) -> None:
        super().__init__()
        self._backend = backend
        self._max_lines = max(1, int(max_lines))
        self._max_chars = max(200, int(max_chars))

    def _transform(self, request: Any) -> Any:
        if self._backend is None:
            return request
        messages = list(getattr(request, "messages", None) or ())
        changed = False
        out = []
        for message in messages:
            if isinstance(message, ToolMessage):
                updated = _augment_message(message, self._backend, max_lines=self._max_lines, max_chars=self._max_chars)
                if updated is not message:
                    changed = True
                out.append(updated)
            else:
                out.append(message)
        if not changed:
            return request
        return request.override(messages=out)

    def wrap_model_call(self, request, handler):
        return handler(self._transform(request))

    async def awrap_model_call(self, request, handler):
        return await handler(self._transform(request))
