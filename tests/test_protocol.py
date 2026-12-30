import os
from uuid import uuid4

import httpx
import pytest
from ag_ui.core import AssistantMessage, RunAgentInput, UserMessage
from pydantic import ValidationError
from reflex_agentkit import HttpAGUIClient

from agui_client.demo import app
from agui_client.protocol import DEMO_ROWS, UiEvent, Workspace, discover, gateway_input, server_url


def run_input() -> RunAgentInput:
    return RunAgentInput(
        thread_id="thread-test",
        run_id="run-test",
        messages=[
            UserMessage(id="old-user", content="hello"),
            AssistantMessage(id="old-assistant", content="hello"),
            UserMessage(id="new-user", content="select RU-002; filter review; report; chart; table; metric"),
        ],
        tools=[],
        context=[],
        state={},
        forwarded_props={},
    )


def test_gateway_keeps_only_final_user_message():
    original = run_input()
    normalized = gateway_input(original)
    assert [m.id for m in normalized.messages] == ["new-user"]
    assert len(original.messages) == 3


@pytest.mark.parametrize("url", ["file:///etc/passwd", "https://user:secret@host", "https://host?q=1", ""])
def test_rejects_unsafe_server_url(url: str):
    with pytest.raises(ValueError):
        server_url(url)


def test_server_path_prefix():
    assert server_url(" https://example.org/gateway/ ") == "https://example.org/gateway"


def test_unknown_row_rejects_entire_batch():
    workspace = Workspace()
    event = UiEvent.model_validate(
        {
            "version": 1,
            "id": "batch",
            "commands": [{"kind": "set_filter", "status": "review"}, {"kind": "select_row", "row_id": "missing"}],
        }
    )
    with pytest.raises(ValueError, match="Unknown requirement row"):
        workspace.apply(event, DEMO_ROWS)
    assert workspace.status_filter == "all"


@pytest.mark.parametrize(
    "command",
    [
        {"kind": "navigate", "view": "https://evil.example"},
        {"kind": "execute", "code": "print('not allowed')"},
        {"kind": "set_filter", "status": "review", "code": "not allowed"},
        {"kind": "chart", "title": "bad", "points": [{"name": "bad", "value": float("nan")}]},
    ],
)
def test_rejects_unknown_or_unsafe_ui_commands(command: dict[str, object]):
    with pytest.raises(ValidationError):
        UiEvent.model_validate({"version": 1, "id": "invalid", "commands": [command]})


def test_bounds_table_data():
    with pytest.raises(ValidationError):
        UiEvent.model_validate(
            {
                "version": 1,
                "id": "oversized",
                "commands": [{"kind": "table", "title": "large", "rows": [DEMO_ROWS[0].model_dump()] * 101}],
            }
        )


async def test_agentkit_http_stream_applies_demo_commands():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as transport:
        client = HttpAGUIClient("http://demo/agent?profile=demo", http_client=transport)
        body = run_input().model_copy(update={"thread_id": str(uuid4()), "run_id": str(uuid4())})
        events = [event async for event in client.stream(gateway_input(body))]
    custom = next(event for event in events if event.type == "CUSTOM")
    event = UiEvent.model_validate(custom.model_dump()["value"])
    workspace = Workspace().apply(event, DEMO_ROWS)
    assert (workspace.selected_row, workspace.status_filter, workspace.view) == ("RU-002", "review", "report")
    assert len(workspace.tables) == len(workspace.charts) == len(workspace.metrics) == 1
    assert events[0].type == "RUN_STARTED"
    assert events[-1].type == "RUN_FINISHED"


def test_rejects_non_user_final_message():
    body = run_input().model_copy(update={"messages": [AssistantMessage(id="assistant", content="hello")]})
    with pytest.raises(ValueError, match="final user"):
        gateway_input(body)


@pytest.mark.parametrize("answer", ["", {"approved": True}])
def test_rejects_unsupported_clarification_answer(answer: object):
    body = run_input().model_copy(
        update={
            "resume": RunAgentInput.model_validate(
                {
                    **run_input().model_dump(),
                    "resume": [{"interruptId": "question", "status": "resolved", "payload": answer}],
                }
            ).resume
        }
    )
    with pytest.raises(ValueError, match="string clarification"):
        gateway_input(body)


def test_string_clarification_preserves_thread_and_resume():
    body = RunAgentInput.model_validate(
        {
            **run_input().model_dump(),
            "resume": [{"interruptId": "question", "status": "resolved", "payload": "yes"}],
        }
    )
    normalized = gateway_input(body)
    assert normalized.messages == []
    assert normalized.thread_id == body.thread_id
    assert normalized.resume == body.resume


async def test_live_toolkit_gateway_with_fake_model():
    url = os.environ.get("AGUI_TEST_GATEWAY_URL")
    if url is None:
        pytest.skip("Set AGUI_TEST_GATEWAY_URL to a running genai-tk gateway with eval_test using a fake model.")
    catalog = await discover(server_url(url), {})
    profile = next(p for p in catalog.profiles if p.key == "eval_test")
    assert profile.llm and profile.llm.endswith("@fake"), "Live smoke test must not call a real model."
    client = HttpAGUIClient(f"{url}/agent?profile=eval_test")
    try:
        body = run_input().model_copy(update={"thread_id": str(uuid4()), "run_id": str(uuid4())})
        events = [event async for event in client.stream(gateway_input(body))]
    finally:
        await client.aclose()
    assert events[0].type == "RUN_STARTED"
    assert events[-1].type == "RUN_FINISHED"
    assert any(event.type == "TEXT_MESSAGE_CONTENT" for event in events)
