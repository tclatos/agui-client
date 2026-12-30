"""Toolkit discovery and the deliberately restricted UI command catalog."""

from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx
from ag_ui.core import RunAgentInput
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class Profile(BaseModel):
    key: str = Field(min_length=1)
    name: str
    harness: str = ""
    llm: str | None = None
    description: str = ""
    capabilities: dict[str, bool] = Field(default_factory=dict)


class Task(BaseModel):
    key: str
    name: str
    profiles: dict[str, str]


class Health(BaseModel):
    status: str
    default_profile: str | None = None


class Discovery(BaseModel):
    profiles: list[Profile]
    tasks: list[Task]
    default_profile: str
    notice: str = ""


def server_url(value: str) -> str:
    parts = urlsplit(value.strip())
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise ValueError("AGUI_SERVER_URL must be an HTTP(S) URL without credentials, query or fragment.")
    return value.strip().rstrip("/")


async def discover(base_url: str, headers: dict[str, str]) -> Discovery:
    async with httpx.AsyncClient(timeout=15, headers=headers) as client:
        health_response = await client.get(f"{base_url}/health")
        health_response.raise_for_status()
        health = Health.model_validate(health_response.json())
        if health.status != "ok":
            raise ValueError("Gateway health is not ok.")
        profiles_response = await client.get(f"{base_url}/profiles")
        profiles_response.raise_for_status()
        profiles = TypeAdapter(list[Profile]).validate_python(profiles_response.json())
        if not profiles:
            raise ValueError("The gateway has no discoverable profiles.")
        tasks_response = await client.get(f"{base_url}/tasks")
        notice = ""
        tasks: list[Task] = []
        if tasks_response.status_code in {404, 405}:
            notice = "Optional task catalog is not supported; select a profile."
        else:
            tasks_response.raise_for_status()
            tasks = TypeAdapter(list[Task]).validate_python(tasks_response.json())
        default = next((p.key for p in profiles if p.key == health.default_profile), profiles[0].key)
        return Discovery(profiles=profiles, tasks=tasks, default_profile=default, notice=notice)


def gateway_input(run_input: RunAgentInput) -> RunAgentInput:
    """Let the gateway own history; never advertise unsupported optional features."""
    if run_input.resume:
        if len(run_input.resume) != 1:
            raise ValueError("The gateway supports exactly one clarification response.")
        answer = run_input.resume[0]
        if answer.status != "resolved" or not isinstance(answer.payload, str) or not answer.payload.strip():
            raise ValueError("The gateway supports resolved, nonempty string clarification answers only.")
        messages = []
    else:
        if not run_input.messages or run_input.messages[-1].role != "user":
            raise ValueError("The gateway requires a final user message.")
        messages = [run_input.messages[-1]]
    return run_input.model_copy(
        update={"messages": messages, "tools": [], "context": [], "state": {}, "forwarded_props": {}}
    )


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RfqRow(StrictModel):
    id: str
    name: str
    status: Literal["open", "review", "approved"]
    cost: float = Field(ge=0, allow_inf_nan=False)


DEMO_ROWS = [
    RfqRow(id="RU-001", name="Service desk", status="open", cost=12000),
    RfqRow(id="RU-002", name="Cloud operations", status="review", cost=28000),
    RfqRow(id="RU-003", name="Workplace", status="approved", cost=18000),
]


class SelectRow(StrictModel):
    kind: Literal["select_row"]
    row_id: str


class SetFilter(StrictModel):
    kind: Literal["set_filter"]
    status: Literal["all", "open", "review", "approved"]


class Navigate(StrictModel):
    kind: Literal["navigate"]
    view: Literal["requirements", "report"]


class TableCard(StrictModel):
    kind: Literal["table"]
    title: str = Field(min_length=1, max_length=120)
    rows: list[RfqRow] = Field(max_length=100)


class ChartPoint(StrictModel):
    name: str = Field(max_length=120)
    value: float = Field(ge=0, allow_inf_nan=False)


class ChartCard(StrictModel):
    kind: Literal["chart"]
    title: str = Field(min_length=1, max_length=120)
    points: list[ChartPoint] = Field(min_length=1, max_length=100)


class MetricCard(StrictModel):
    kind: Literal["metric"]
    title: str = Field(min_length=1, max_length=120)
    value: str = Field(max_length=120)


UiCommand = Annotated[
    SelectRow | SetFilter | Navigate | TableCard | ChartCard | MetricCard, Field(discriminator="kind")
]


class UiEvent(StrictModel):
    version: Literal[1]
    id: str = Field(min_length=1, max_length=120)
    commands: list[UiCommand] = Field(min_length=1, max_length=10)


class Workspace(StrictModel):
    selected_row: str = ""
    status_filter: Literal["all", "open", "review", "approved"] = "all"
    view: Literal["requirements", "report"] = "requirements"
    tables: list[TableCard] = Field(default_factory=list)
    charts: list[ChartCard] = Field(default_factory=list)
    metrics: list[MetricCard] = Field(default_factory=list)

    def apply(self, event: UiEvent, rows: list[RfqRow]) -> "Workspace":
        """Validate the whole batch before exposing any UI changes."""
        updated = self.model_copy(deep=True)
        known_ids = {row.id for row in rows}
        for command in event.commands:
            match command:
                case SelectRow():
                    if command.row_id not in known_ids:
                        raise ValueError(f"Unknown requirement row: {command.row_id}")
                    updated.selected_row = command.row_id
                case SetFilter():
                    updated.status_filter = command.status
                case Navigate():
                    updated.view = command.view
                case TableCard():
                    updated.tables = [*updated.tables, command][-20:]
                case ChartCard():
                    updated.charts = [*updated.charts, command][-20:]
                case MetricCard():
                    updated.metrics = [*updated.metrics, command][-20:]
        return updated
