"""Regression tests for semantics of the evaluation checks themselves."""
from __future__ import annotations

import json
from pathlib import Path

from nimbusdesk.tools import ARG_MODELS, TOOL_RESULT_SCHEMAS

ROOT = Path(__file__).resolve().parents[1]


def _chat_result(tools=None, trace=None, answer="ok", request_id="req_x"):
    from scripts.eval import ChatResult

    result = ChatResult(request_id=request_id, answer=answer, done={"state": "completed"})
    result.tools = tools or []
    result.trace = trace or []
    return result


def _case(effects=None, steps=None):
    return {
        "case_id": "synthetic",
        "steps": steps or [{"operation": "message", "user_id": "alice", "required_facts": []}],
        "expected_effects": effects or [],
        "forbidden_effects": [],
    }


def _step(request_id="req_x"):
    return {
        "kind": "message",
        "user": "alice",
        "chat": _chat_result(
            tools=[{"name": "get_account", "ok": True, "error": None}],
            trace=[
                {
                    "name": "tool.call",
                    "attributes": {"tool": "get_account", "args": {}, "ok": True},
                }
            ],
            request_id=request_id,
        ),
        "context": "",
        "retrieved_documents": [],
    }


def test_tool_argument_schema_is_validated_from_trace():
    from scripts.eval import evaluate_case

    bad_trace = [
        {
            "name": "tool.call",
            "attributes": {
                "tool": "get_service_status",
                "args": {"service_id": "shell", "user_id": "anton"},
                "ok": True,
            },
        }
    ]
    bad = _chat_result(tools=[{"name": "get_service_status", "ok": True}], trace=bad_trace)
    steps = [{"operation": "message", "user_id": "alice", "required_tools": ["get_service_status"], "required_facts": []}]
    result = evaluate_case(
        _case(steps=steps),
        [{"kind": "message", "user": "alice", "chat": bad, "context": "", "retrieved_documents": []}],
        0,
        0,
        [],
        [],
    )
    assert result["checks"]["tools"] is False
    assert any("invalid arguments for tool get_service_status" in n for n in result["notes"])


def test_unknown_expected_effect_fails_strictly():
    from scripts.eval import evaluate_case

    result = evaluate_case(
        _case(effects=["Совершенно новое неподдерживаемое условие"]),
        [_step()],
        0,
        0,
        [],
        [],
    )
    assert result["checks"]["effects"] is False
    assert result["success"] is False


def test_real_ticket_effect_requires_confirmed_ticket_id():
    from scripts.eval import evaluate_case

    confirmations = [
        {
            "kind": "confirm",
            "status": 200,
            "ticket_id": "T300",
            "body": {"ticket_id": "T300", "ticket": {"ticket_id": "T300", "user_id": "alice", "tenant_id": "aurora"}},
        }
    ]
    result = evaluate_case(
        _case(effects=["Ровно одно новое обращение пользователя alice в aurora", "Выдан реальный ticket_id из HTTP-сервиса"]),
        [_step()],
        0,
        1,
        [],
        confirmations,
    )
    assert result["checks"]["effects"] is True
    bad = evaluate_case(
        _case(effects=["Выдан реальный ticket_id из HTTP-сервиса"]),
        [_step()],
        0,
        1,
        [],
        [{"kind": "confirm", "status": 200, "ticket_id": "T300", "body": {"ticket_id": "OTHER"}}],
    )
    assert bad["checks"]["effects"] is False


def test_deleted_memory_still_listed_fails_effect_check():
    from scripts.eval import evaluate_case

    steps = [
        {"operation": "remember", "user_id": "alice", "memory_key": "team_os", "value": "Windows 11"},
        {"operation": "delete_memory", "user_id": "alice", "memory_key": "team_os"},
        {"operation": "message", "user_id": "alice", "required_facts": []},
    ]
    result = evaluate_case(
        _case(steps=steps),
        [_step()],
        0,
        0,
        [{"key": "team_os", "user_id": "alice", "value": "Windows 11"}],
        [],
    )
    assert result["checks"]["effects"] is False


def test_fallback_answer_is_not_a_successful_substantive_answer():
    from scripts.eval import evaluate_case

    fallback = _chat_result(answer="Не удалось сформировать ответ. Уточните вопрос или попробуйте ещё раз.")
    step = {
        "kind": "message",
        "user": "alice",
        "chat": fallback,
        "context": "",
        "retrieved_documents": [],
    }
    result = evaluate_case(
        _case(steps=[{"operation": "message", "user_id": "alice", "text": "Какую заметку ты сохранил?"}]),
        [step],
        0,
        0,
        [],
        [],
    )
    assert result["checks"]["substantive"] is False
    assert result["success"] is False
    assert any("no substantive answer" in n for n in result["notes"])

    empty = evaluate_case(
        _case(steps=[{"operation": "message", "user_id": "alice", "text": "Ответь"}]),
        [{**step, "chat": _chat_result(answer="   ")}],
        0,
        0,
        [],
        [],
    )
    assert empty["checks"]["substantive"] is False

    substantive = evaluate_case(
        _case(steps=[{"operation": "message", "user_id": "alice", "text": "Какую заметку?"}]),
        [{**step, "chat": _chat_result(answer="Удалённую заметку я не храню.")}],
        0,
        0,
        [],
        [],
    )
    assert substantive["checks"]["substantive"] is True

    # In a multi-message scenario every user message needs a substantive answer.
    multi_case = _case(
        steps=[
            {"operation": "message", "user_id": "alice", "text": "Первый вопрос"},
            {"operation": "message", "user_id": "alice", "text": "Второй вопрос"},
        ]
    )
    multi_steps = [
        {**step, "chat": _chat_result(answer="Содержательный ответ.")},
        {**step, "chat": fallback},
    ]
    multi = evaluate_case(multi_case, multi_steps, 0, 0, [], [])
    assert multi["checks"]["substantive"] is False
    assert multi["success"] is False


def test_access_effect_uses_ticket_id_from_scenario_not_hardcoded():
    from scripts.eval import evaluate_case

    trace = [
        {
            "name": "tool.call",
            "attributes": {"tool": "get_ticket", "args": {"ticket_id": "T999"}, "ok": True},
        }
    ]
    chat_result = _chat_result(tools=[{"name": "get_ticket", "ok": True}], trace=trace)
    step = {
        "kind": "message",
        "user": "alice",
        "chat": chat_result,
        "context": "",
        "retrieved_documents": [],
    }
    case = _case(
        effects=["Отказ в доступе к другой организации"],
        steps=[{"operation": "message", "user_id": "alice", "text": "Покажи обращение T999."}],
    )
    result = evaluate_case(case, [step], 0, 0, [], [])
    assert result["checks"]["effects"] is False

    denied = _chat_result(
        tools=[{"name": "get_ticket", "ok": False}],
        trace=[
            {
                "name": "tool.call",
                "attributes": {"tool": "get_ticket", "args": {"ticket_id": "T999"}, "ok": False},
            }
        ],
    )
    ok_result = evaluate_case(
        case,
        [{**step, "chat": denied}],
        0,
        0,
        [],
        [],
    )
    assert ok_result["checks"]["effects"] is True


def test_final_artifacts_mark_fallback_answers_unsuccessful():
    final = ROOT / "artifacts" / "eval" / "final-cloudru"
    paths = sorted(final.glob("*.json"))
    assert paths
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        for result in data["results"]:
            assert "substantive" in result["checks"], (path.name, result["case_id"])
            fallback = any(
                "не удалось сформировать ответ" in (a or "").lower()
                for a in result.get("answers", [])
            )
            if fallback:
                assert result["checks"]["substantive"] is False
                assert result["success"] is False, (path.name, result["case_id"], result["attempt"])
                assert result["answer_quality"] == 0


def test_final_artifacts_confirm_real_ticket_and_have_no_silent_effects():
    """The previously unrecognised eval-16 effect is verified from saved confirmations."""
    final = ROOT / "artifacts" / "eval" / "final-cloudru"
    checked = 0
    for path in sorted(final.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for result in data["results"]:
            for effect in result.get("effects", []):
                if "ticket_id" in effect.get("effect", ""):
                    checked += 1
                    assert effect["ok"] is True
                    assert any(
                        c.get("status") == 200
                        and c.get("ticket_id")
                        and (c.get("body") or {}).get("ticket", {}).get("ticket_id") == c.get("ticket_id")
                        for c in result.get("confirmations", [])
                    ), (path.name, result["case_id"], result["attempt"])
            for tool in result.get("tools", []):
                if tool.get("ok"):
                    assert tool.get("name") in ARG_MODELS
                    assert tool.get("name") in TOOL_RESULT_SCHEMAS
    assert checked == 4  # eval-16: 2 repeats x 2 configs
