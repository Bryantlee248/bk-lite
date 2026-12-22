"""P2-18 回归：token usage 统计链路统一出口。

缺陷：Agent 层只累加 reported=True 的调用（未上报计入 missing_usage_calls 且保持 0，
不估算），而 skillrequestlog 的 response_detail 只有 OpenAI 信封（usage/choices），
没有 llm_call_count / usage_calls / missing_usage_calls，且 total_tokens 由
prompt+completion 重新计算；OpenAI 流式路径（sse_chat）则完全不记录 usage。
结果同一次执行在日志里「总 token 非 0」与「missing_usage_calls=2」并存却无法对账。
"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from apps.opspilot.metis.llm.common.token_usage import summarize_usage_calls
from apps.opspilot.utils import sse_chat

pytestmark = pytest.mark.unit


def _usage_calls():
    return [
        {
            "call_index": 1,
            "prompt_tokens": 2660,
            "completion_tokens": 63,
            "total_tokens": 2723,
            "reported": True,
            "visible_tool_count": 1,
            "visible_tools": ["monitor_list_objects"],
        },
        {
            "call_index": 2,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "reported": False,
            "visible_tool_count": 0,
            "visible_tools": [],
        },
    ]


def test_summarize_usage_calls_counts_missing_reported():
    summary = summarize_usage_calls(_usage_calls(), 2)
    assert summary == {"llm_call_count": 2, "missing_usage_calls": 1}


def test_summarize_usage_calls_falls_back_to_call_list_length():
    assert summarize_usage_calls(_usage_calls(), None)["llm_call_count"] == 2
    assert summarize_usage_calls(None, -1) == {"llm_call_count": 0, "missing_usage_calls": 0}


def test_get_chat_msg_logs_agent_layer_usage_fields():
    from apps.opspilot.views import get_chat_msg

    skill_obj = SimpleNamespace(name="POC-助手", id=7, enable_rag_knowledge_source=False)
    usage_calls = _usage_calls()
    agent_result = {
        "message": "ok",
        "prompt_tokens": 2660,
        "completion_tokens": 63,
        "total_tokens": 2723,
        "llm_call_count": 2,
        "token_usage_calls": usage_calls,
    }

    with patch("apps.opspilot.views.chat_flow.ChatService.invoke_chat", return_value=(agent_result, {}, {})), patch(
        "apps.opspilot.views.chat_flow.insert_skill_log"
    ) as insert_log:
        return_data, content, is_error = get_chat_msg(
            current_ip="127.0.0.1",
            kwargs={"model": "POC-助手"},
            params={"user_message": "hi"},
            skill_obj=skill_obj,
            user_message="hi",
        )

    assert not is_error and content == "ok"
    # HTTP 响应形状不变：Agent 层字段只进日志明细
    assert "llm_call_count" not in return_data
    assert "usage_calls" not in return_data
    assert return_data["usage"]["total_tokens"] == 2723

    log_detail = insert_log.call_args.args[2]
    assert log_detail["usage"]["total_tokens"] == 2723
    assert log_detail["llm_call_count"] == 2
    assert log_detail["missing_usage_calls"] == 1
    assert log_detail["usage_calls"] == usage_calls


def test_get_chat_msg_total_tokens_prefers_agent_layer_value():
    from apps.opspilot.views import get_chat_msg

    skill_obj = SimpleNamespace(name="POC-助手", id=7, enable_rag_knowledge_source=False)
    agent_result = {
        "message": "ok",
        "prompt_tokens": 10,
        "completion_tokens": 20,
        "total_tokens": 99,
        "token_usage_calls": [],
    }

    with patch("apps.opspilot.views.chat_flow.ChatService.invoke_chat", return_value=(agent_result, {}, {})), patch(
        "apps.opspilot.views.chat_flow.insert_skill_log"
    ):
        return_data, _, _ = get_chat_msg(
            current_ip="127.0.0.1",
            kwargs={"model": "POC-助手"},
            params={"user_message": "hi"},
            skill_obj=skill_obj,
            user_message="hi",
        )

    assert return_data["usage"]["total_tokens"] == 99


@pytest.mark.asyncio
async def test_stream_generator_logs_usage_from_same_accumulator():
    from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator

    class _Graph:
        async def agui_stream(self, _request, token_usage_accumulator=None):
            assert isinstance(token_usage_accumulator, TokenUsageAccumulator)
            token_usage_accumulator.add(
                "run-1",
                SimpleNamespace(usage_metadata={"prompt_tokens": 100, "completion_tokens": 20}),
            )
            yield 'data: {"type":"TEXT_MESSAGE_CONTENT","delta":"hello"}\n\n'

    recorded = {}

    def _fake_insert(current_ip, skill_id, response_detail, request_detail, state=True, user_message=""):
        recorded["detail"] = response_detail

    with patch("apps.opspilot.utils.sse_chat.create_agent_instance", return_value=(_Graph(), SimpleNamespace())), patch(
        "apps.opspilot.utils.sse_chat._prepare_stream_prerequisites",
        return_value=("basic", {"locale": "en"}),
    ), patch("apps.opspilot.utils.sse_chat.insert_skill_log", side_effect=_fake_insert):
        gen = sse_chat.create_stream_generator(
            {"locale": "en", "llm_model": 1, "show_think": False},
            "skill",
            {},
            "127.0.0.1",
            "hi",
        )
        async for _line in gen:
            pass

    detail = recorded["detail"]
    assert detail["usage"] == {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}
    assert detail["llm_call_count"] == 1
    assert detail["missing_usage_calls"] == 0
    assert detail["usage_calls"][0]["reported"] is True


@pytest.mark.asyncio
async def test_generate_agent_stream_emits_usage_before_stats_and_keeps_stats_last():
    from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator

    class _Graph:
        async def agui_stream(self, _request, token_usage_accumulator=None):
            token_usage_accumulator.add(
                "run-1",
                SimpleNamespace(usage_metadata={"prompt_tokens": 5, "completion_tokens": 5}),
            )
            yield 'data: {"type":"TEXT_MESSAGE_CONTENT","delta":"hi"}\n\n'

    acc = TokenUsageAccumulator()
    events = [
        event
        async for event in sse_chat._generate_agent_stream(_Graph(), SimpleNamespace(), "skill", False, acc)
    ]
    tuples = [event for event in events if isinstance(event, tuple)]
    assert tuples[-1] == ("STATS", "hi")
    usage_event = next(event for event in tuples if event[0] == "STATS_USAGE")
    assert usage_event[1]["usage"]["total_tokens"] == 10
    assert usage_event[1]["llm_call_count"] == 1
    assert json.loads(events[0][6:])["choices"][0]["delta"]["content"] == "hi"
