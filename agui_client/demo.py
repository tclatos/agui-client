"""Deterministic protocol demo: no LLM, credentials, or RFQ customer data."""

import asyncio
from collections.abc import AsyncIterator
from uuid import uuid4

from ag_ui.core import (
    CustomEvent,
    RunAgentInput,
    RunFinishedEvent,
    RunFinishedSuccessOutcome,
    RunStartedEvent,
    TextMessageContentEvent,
    TextMessageEndEvent,
    TextMessageStartEvent,
)
from ag_ui.encoder import EventEncoder
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse

from agui_client.protocol import (
    DEMO_ROWS,
    ChartCard,
    ChartPoint,
    MetricCard,
    Navigate,
    SelectRow,
    SetFilter,
    TableCard,
    UiCommand,
    UiEvent,
    gateway_input,
)

app = FastAPI(title="AG-UI synthetic RFQ demo (not an LLM)")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "default_profile": "demo"}


@app.get("/profiles")
def profiles() -> list[dict[str, object]]:
    return [
        {
            "key": "demo",
            "name": "Scripted UI demo (no LLM)",
            "harness": "scripted",
            "llm": None,
            "capabilities": {"thread_history": False},
        }
    ]


@app.get("/tasks")
def tasks() -> list[dict[str, object]]:
    return [{"key": "rfq-demo", "name": "Synthetic RFQ workspace", "profiles": {"scripted": "demo"}}]


def demo_commands(text: str) -> list[UiCommand]:
    lowered = text.lower()
    commands: list[UiCommand] = []
    if "select" in lowered:
        row = next((row for row in DEMO_ROWS if row.id.lower() in lowered), None)
        if row is None:
            raise ValueError("Use select RU-001, select RU-002 or select RU-003.")
        commands.append(SelectRow(kind="select_row", row_id=row.id))
    if "filter" in lowered:
        status = next((s for s in ["open", "review", "approved", "all"] if s in lowered), None)
        if status is None:
            raise ValueError("Use filter open, review, approved or all.")
        commands.append(SetFilter.model_validate({"kind": "set_filter", "status": status}))
    if "report" in lowered:
        commands.append(Navigate(kind="navigate", view="report"))
    if "requirements" in lowered:
        commands.append(Navigate(kind="navigate", view="requirements"))
    if "table" in lowered:
        commands.append(TableCard(kind="table", title="Synthetic requirement costs (EUR)", rows=DEMO_ROWS))
    if "chart" in lowered:
        commands.append(
            ChartCard(
                kind="chart",
                title="Synthetic requirement costs (EUR)",
                points=[ChartPoint(name=row.id, value=row.cost) for row in DEMO_ROWS],
            )
        )
    if "metric" in lowered:
        commands.append(MetricCard(kind="metric", title="Synthetic total (EUR)", value="58,000"))
    return commands


@app.post("/agent")
async def agent(body: RunAgentInput, profile: str = "demo") -> StreamingResponse:
    if profile != "demo":
        raise HTTPException(404, "Unknown demo profile")
    if body.resume:
        raise HTTPException(400, "The scripted demo does not support interrupts")
    try:
        normalized = gateway_input(body)
        content = normalized.messages[-1].content
        if not isinstance(content, str):
            raise ValueError("Text messages only")
        commands = demo_commands(content)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    async def events() -> AsyncIterator[str]:
        encoder = EventEncoder()
        message_id = str(uuid4())
        yield encoder.encode(RunStartedEvent(thread_id=body.thread_id, run_id=body.run_id))
        yield encoder.encode(TextMessageStartEvent(message_id=message_id, role="assistant"))
        text = (
            "Scripted demo, not an LLM. Requested UI commands are validated by the client."
            if commands
            else "Scripted demo. Try: select RU-002; filter review; report; chart; table; metric."
        )
        for word in text.split():
            yield encoder.encode(TextMessageContentEvent(message_id=message_id, delta=f"{word} "))
            await asyncio.sleep(0.02)
        yield encoder.encode(TextMessageEndEvent(message_id=message_id))
        if commands:
            event = UiEvent(version=1, id=body.run_id, commands=commands)
            yield encoder.encode(CustomEvent(name="rfq_ui", value=event.model_dump(mode="json")))
        yield encoder.encode(
            RunFinishedEvent(thread_id=body.thread_id, run_id=body.run_id, outcome=RunFinishedSuccessOutcome())
        )

    return StreamingResponse(events(), media_type="text/event-stream")
