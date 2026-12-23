"""P1-10: stage timing model_call_ms breakdown for plan_step / planned_summary / planned_run."""

from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage, HumanMessage

from apps.opspilot.metis.llm.agent.stage_timing import STAGE_TIMING_LOG
from apps.opspilot.metis.llm.chain.node import ToolsNodes
from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator
from apps.opspilot.metis.llm.middleware.token_usage import TokenUsageTrackingMiddleware
from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request, _tool

pytestmark = pytest.mark.unit


def _stage_map(caplog):
    return {record.args[0]: record for record in caplog.records if record.name == "opspilot" and record.msg == STAGE_TIMING_LOG}


def test_token_usage_middleware_accumulates_model_call_ms(monkeypatch):
    clock = {"now": 100.0}

    def fake_monotonic():
        return clock["now"]

    monkeypatch.setattr("apps.opspilot.metis.llm.middleware.token_usage.time.monotonic", fake_monotonic)
    accumulator = TokenUsageAccumulator()
    middleware = TokenUsageTrackingMiddleware(accumulator)
    message = AIMessage(
        content="ok",
        usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
    )

    def handler(_request):
        clock["now"] += 1.25
        return ModelResponse(result=[message])

    middleware.wrap_model_call(SimpleNamespace(tools=[]), handler)
    assert accumulator.model_call_ms == 1250
    assert accumulator.call_count == 1

    async def _handler(_request):
        clock["now"] += 0.5
        return ModelResponse(result=[message])

    asyncio.run(middleware.awrap_model_call(SimpleNamespace(tools=[]), _handler))
    assert accumulator.model_call_ms == 1750


def test_plan_step_and_run_log_model_call_ms_delta(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="opspilot")
    accumulator = TokenUsageAccumulator()
    node = ToolsNodes()
    node.all_tools = [_tool("cmdb_search_instances")]
    req = _request(user_message="这台机器纳管了吗", thread_id="thread-p1-10")

    gb = _FakeGraphBuilder()
    name = asyncio.run(node.build_deepagent_nodes(gb, composite_node_name="deep_agent"))
    wrapper = gb.nodes[name]
    fake_agent = MagicMock()

    async def _ainvoke(payload, config=None):
        accumulator.model_call_ms += 2500
        return {
            **payload,
            "messages": list(payload["messages"]) + [AIMessage(content="步骤结果")],
        }

    fake_agent.ainvoke = _ainvoke

    class _FakeLLM:
        async def ainvoke(self, messages, config=None):
            return AIMessage(
                content=json.dumps(
                    {
                        "goal": "查纳管",
                        "steps": [{"objective": "查CMDB", "tools": ["cmdb_search_instances"]}],
                    },
                    ensure_ascii=False,
                )
            )

    with (
        patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch.object(ToolsNodes, "_collect_deepagent_tools", return_value=node.all_tools),
        patch("apps.opspilot.metis.llm.chain.node.create_planned_agent", return_value=fake_agent),
        patch("apps.opspilot.metis.llm.chain.node.create_deep_agent", return_value=fake_agent),
        patch.object(ToolsNodes, "get_llm_client", return_value=_FakeLLM()),
    ):
        asyncio.run(
            wrapper(
                {"messages": [HumanMessage(content="这台机器纳管了吗")]},
                {"configurable": {"graph_request": req, "token_usage_accumulator": accumulator}},
            )
        )

    stages = _stage_map(caplog)
    # step 2500ms, summary 2500ms -> run total 5000ms
    assert stages["plan_step"].args[8] == 2500
    assert stages["planned_summary"].args[8] == 2500
    assert stages["planned_run"].args[8] == 5000
