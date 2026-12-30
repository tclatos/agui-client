import pytest

from agui_client.state import ClientState


@pytest.fixture
def state() -> ClientState:
    return ClientState(_reflex_internal_init=True)  # ty: ignore[unknown-argument] - Reflex's metaclass accepts this flag.


def command(row_id: str = "RU-002") -> dict[str, object]:
    return {"version": 1, "id": "event-one", "commands": [{"kind": "select_row", "row_id": row_id}]}


async def test_agent_commands_require_opt_in(state: ClientState):
    await state.on_custom_event("rfq_ui", command())
    assert state.workspace.selected_row == ""
    assert "not applied" in state.ui_error


async def test_replay_is_idempotent_and_conflicting_reuse_is_rejected(state: ClientState):
    state.toggle_ui_commands(True)
    await state.on_custom_event("rfq_ui", command())
    await state.on_custom_event("rfq_ui", command())
    assert state.workspace.selected_row == "RU-002"
    await state.on_custom_event("rfq_ui", command("RU-001"))
    assert state.workspace.selected_row == "RU-002"
    assert "reused" in state.ui_error


async def test_new_conversation_resets_workspace_and_event_ids(state: ClientState):
    state.toggle_ui_commands(True)
    await state.on_custom_event("rfq_ui", command())
    before = state.thread_id
    state.clear_conversation()
    assert state.thread_id != before
    assert state.workspace.selected_row == ""
    await state.on_custom_event("rfq_ui", command("RU-001"))
    assert state.workspace.selected_row == "RU-001"


def test_manual_selection_rejects_unknown_row(state: ClientState):
    state.select_row("unknown")
    assert state.workspace.selected_row == ""
    assert "Unknown requirement row" in state.ui_error


def test_submit_uses_current_form_text_not_debounced_draft(state: ClientState):
    state.online = True
    state.draft = "old prompt"
    state.submit_message({"message": "metric"})
    assert state.messages[-1].content == "metric"
    assert state.draft == ""
