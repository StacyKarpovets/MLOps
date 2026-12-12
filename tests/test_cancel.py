from __future__ import annotations

import asyncio

from nimbusdesk.agent import run_agent
from nimbusdesk.config import load_config
from nimbusdesk.llm import BaseProvider, LLMResponse
from nimbusdesk.security import Identity
from nimbusdesk.tracing import Tracer


class SlowProvider(BaseProvider):
    name = "slow-test"

    async def complete(self, messages, tools, on_delta=None, max_output_tokens=800, temperature=0.0, fault=None):
        await asyncio.sleep(0.2)
        return LLMResponse(content="ответ", model="slow", prompt_tokens=1, completion_tokens=1)


def test_cancellation_stops_the_agent_loop(env, tmp_path):
    cfg = load_config()
    identity = Identity("alice", "aurora", "user", "tok-alice")
    cancelled = {"value": False}

    async def scenario():
        async def emit(event, data):
            return None

        async def flip():
            await asyncio.sleep(0.05)
            cancelled["value"] = True

        task = asyncio.create_task(flip())
        result = await run_agent(
            request_id="req-cancel-test",
            identity=identity,
            namespace="cancel-ns",
            user_text="Какой тариф?",
            history=[],
            config=cfg,
            provider=SlowProvider(cfg),
            tracer=Tracer(tmp_path / "cancel-traces"),
            emit=emit,
            is_cancelled=lambda: cancelled["value"],
        )
        await task
        return result

    result = asyncio.run(scenario())
    assert result.status == "cancelled"
    assert result.answer == ""


class TokenProvider(BaseProvider):
    name = "token-test"

    async def complete(self, messages, tools, on_delta=None, max_output_tokens=800, temperature=0.0, fault=None):
        if on_delta:
            await on_delta("частичный ")
            await on_delta("ответ")
        return LLMResponse(content="частичный ответ", model="token", prompt_tokens=1, completion_tokens=1)


def test_cancellation_during_token_stream(env, tmp_path):
    cfg = load_config()
    identity = Identity("alice", "aurora", "user", "tok-alice")
    cancelled = {"value": True}  # cancelled before the first token is emitted

    async def scenario():
        async def emit(event, data):
            return None

        return await run_agent(
            request_id="req-cancel-token",
            identity=identity,
            namespace="cancel-token",
            user_text="Какой тариф?",
            history=[],
            config=cfg,
            provider=TokenProvider(cfg),
            tracer=Tracer(tmp_path / "cancel-token-traces"),
            emit=emit,
            is_cancelled=lambda: cancelled["value"],
        )

    result = asyncio.run(scenario())
    assert result.status == "cancelled"
