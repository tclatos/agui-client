import json
import os
from typing import ClassVar
from urllib.parse import quote

import httpx
import reflex as rx
from ag_ui.core import RunAgentInput
from loguru import logger
from pydantic import ValidationError
from reflex.event import EventSpec
from reflex_agentkit import AgentState, HttpAGUIClient

from agui_client.protocol import (
    DEMO_ROWS,
    Profile,
    RfqRow,
    UiEvent,
    Workspace,
    discover,
    gateway_input,
    server_url,
)

SERVER_URL = server_url(os.environ.get("AGUI_SERVER_URL", "http://127.0.0.1:8000"))


def auth_headers() -> dict[str, str]:
    token = os.environ.get("AGUI_BEARER_TOKEN", "")
    if token and not SERVER_URL.startswith("https://"):
        raise ValueError("Use HTTPS when configuring AGUI_BEARER_TOKEN.")
    return {"Authorization": f"Bearer {token}"} if token else {}


class ClientState(AgentState, rx.State):
    agent: ClassVar = HttpAGUIClient(f"{SERVER_URL}/agent")
    profiles: list[Profile] = []
    profile_key: str = ""
    profile_options: list[str] = []
    task_labels: list[str] = []
    online: bool = False
    notice: str = ""
    ui_error: str = ""
    draft: str = ""
    rows: list[RfqRow] = DEMO_ROWS
    workspace: Workspace = Workspace()
    event_log: list[str] = []
    accept_ui_commands: bool = False
    _applied_events: dict[str, str] = {}

    @rx.var
    def endpoint(self) -> str:
        return SERVER_URL

    @rx.var
    def selected_profile_info(self) -> str:
        profile = next((p for p in self.profiles if p.key == self.profile_key), None)
        if profile is None:
            return "Not connected"
        history = "server history enabled" if profile.capabilities.get("thread_history") else "no server memory"
        return f"{profile.name} | {profile.harness} | {profile.llm or 'Model not reported'} | {history}"

    @rx.var
    def visible_rows(self) -> list[RfqRow]:
        return [r for r in self.rows if self.workspace.status_filter in {"all", r.status}]

    @rx.event
    async def connect(self) -> None:
        if self.is_running or self.awaiting_input:
            self.notice = "Finish the current run or choose New conversation before reconnecting."
            return
        self.online = False
        self.profiles = []
        self.profile_options = []
        self.profile_key = ""
        self.task_labels = []
        try:
            result = await discover(SERVER_URL, auth_headers())
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("AG-UI discovery failed: {}", type(exc).__name__)
            self.notice = f"Discovery failed ({type(exc).__name__}). Check gateway URL, health and catalog."
            return
        self._clear_conversation()
        self.profiles = result.profiles
        self.profile_options = [p.key for p in result.profiles]
        self.profile_key = result.default_profile
        self.task_labels = [
            f"{task.name}: {harness} -> {key}"
            for task in result.tasks
            for harness, key in task.profiles.items()
            if any(p.key == key and p.harness == harness for p in result.profiles)
        ]
        self.notice = result.notice
        self.online = True

    def create_client(self) -> HttpAGUIClient:
        if not self.online or self.profile_key not in self.profile_options:
            raise ValueError("Connect and select a discovered profile before sending.")
        return HttpAGUIClient(f"{SERVER_URL}/agent?profile={quote(self.profile_key, safe='')}", headers=auth_headers())

    def prepare_run_input(self, run_input: RunAgentInput) -> RunAgentInput:
        return gateway_input(run_input)

    @rx.event
    def choose_profile(self, key: str) -> None:
        if self.is_running or self.awaiting_input:
            self.notice = "Finish the current run or choose New conversation before changing profile."
            return
        if key not in self.profile_options:
            self.notice = "Select a discovered profile key."
            return
        self._clear_conversation()
        self.profile_key = key

    def _clear_conversation(self) -> None:
        self.new_thread()
        self.workspace = Workspace()
        self._applied_events = {}
        self.event_log = []
        self.ui_error = ""
        self.draft = ""

    @rx.event
    def clear_conversation(self) -> None:
        self._clear_conversation()

    @rx.event
    def set_draft(self, value: str) -> None:
        self.draft = value

    @rx.event
    def submit_message(self, form_data: dict[str, str]) -> EventSpec | None:
        text = form_data.get("message", "").strip()
        if not self.online or not self.can_send or not text:
            self.notice = "Connect first, finish the current run and enter a message."
            return None
        self.draft = ""
        return self.send_message(text)

    @rx.event
    def submit_answer(self, form_data: dict[str, str]) -> EventSpec | None:
        text = form_data.get("answer", "").strip()
        if not self.awaiting_input or not text:
            self.notice = "Enter an answer to the pending clarification."
            return None
        self.draft = ""
        return self.respond_to_interrupt(text)

    @rx.event
    def toggle_ui_commands(self, value: bool) -> None:
        self.accept_ui_commands = value

    @rx.event
    def select_row(self, row_id: str) -> None:
        try:
            event = UiEvent.model_validate(
                {"version": 1, "id": "manual", "commands": [{"kind": "select_row", "row_id": row_id}]}
            )
            self.workspace = self.workspace.apply(event, self.rows)
            self.ui_error = ""
        except (ValidationError, ValueError) as exc:
            self.ui_error = str(exc)

    @rx.event
    def set_filter(self, status: str) -> None:
        self._manual_command({"kind": "set_filter", "status": status})

    @rx.event
    def set_view(self, view: str) -> None:
        self._manual_command({"kind": "navigate", "view": view})

    def _manual_command(self, command: dict[str, str]) -> None:
        try:
            event = UiEvent.model_validate({"version": 1, "id": "manual", "commands": [command]})
            self.workspace = self.workspace.apply(event, self.rows)
            self.ui_error = ""
        except (ValidationError, ValueError) as exc:
            self.ui_error = str(exc)

    async def on_custom_event(self, name: str, value: object) -> None:
        if name != "rfq_ui":
            self.event_log = [*self.event_log, f"{name}: {json.dumps(value, ensure_ascii=True)}"][-30:]
            return
        if not self.accept_ui_commands:
            self.ui_error = "UI command received but not applied. Enable the opt-in before requesting another."
            return
        try:
            event = UiEvent.model_validate(value)
            serialized = event.model_dump_json()
            if event.id in self._applied_events:
                if self._applied_events[event.id] != serialized:
                    raise ValueError("UI event ID was reused with different commands.")
                return
            if len(self._applied_events) >= 1000:
                raise ValueError("UI event limit reached. Start a new conversation.")
            updated = self.workspace.apply(event, self.rows)
        except (ValidationError, ValueError) as exc:
            logger.warning("Rejected RFQ UI command: {}", type(exc).__name__)
            self.ui_error = f"UI command rejected: {exc}"
            return
        self.workspace = updated
        self._applied_events[event.id] = serialized
        self.ui_error = ""
