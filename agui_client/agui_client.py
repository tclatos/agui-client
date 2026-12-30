import reflex as rx
from reflex.vars import ObjectVar
from reflex_agentkit.components import run_status_bar, tool_call_card
from reflex_agentkit.core.models import ChatMessage

from agui_client.protocol import ChartCard, MetricCard, RfqRow, TableCard
from agui_client.state import ClientState


def plain_code_block(value: rx.Var[str], **_props: object) -> rx.Component:
    return rx.el.pre(value, white_space="pre-wrap")


def chat_message(message: ObjectVar[ChatMessage]) -> rx.Component:
    return rx.card(
        rx.text(message.role, weight="bold"),
        rx.cond(
            message.reasoning != "",
            rx.el.details(rx.el.summary("Reasoning"), rx.text(message.reasoning, white_space="pre-wrap")),
        ),
        # Reflex 0.10's default code renderer calls a theme hook inside the message loop.
        rx.markdown(message.content, use_raw=False, component_map={"pre": plain_code_block}),
        rx.foreach(
            ClientState.tool_calls,
            lambda call: rx.cond(call.parent_message_id == message.id, tool_call_card(ClientState, call)),
        ),
        width="100%",
    )


def data_table(rows: rx.Var[list[RfqRow]], selectable: bool = False) -> rx.Component:
    def row(item: ObjectVar[RfqRow]) -> rx.Component:
        return rx.table.row(
            rx.table.cell(item.id),
            rx.table.cell(item.name),
            rx.table.cell(item.status),
            rx.table.cell(item.cost),
            on_click=ClientState.select_row(item.id) if selectable else None,
            background=rx.cond(ClientState.workspace.selected_row == item.id, "var(--accent-3)", "transparent"),
            cursor="pointer" if selectable else "default",
        )

    return rx.table.root(
        rx.table.header(
            rx.table.row(
                rx.table.column_header_cell("ID"),
                rx.table.column_header_cell("Requirement"),
                rx.table.column_header_cell("Status"),
                rx.table.column_header_cell("Cost (EUR)"),
            )
        ),
        rx.table.body(rx.foreach(rows, row)),
        width="100%",
    )


def table_card(card: ObjectVar[TableCard]) -> rx.Component:
    return rx.card(rx.text(card.title, weight="bold"), data_table(card.rows), width="100%")


def chart_card(card: ObjectVar[ChartCard]) -> rx.Component:
    return rx.card(
        rx.text(card.title, weight="bold"),
        rx.recharts.bar_chart(
            rx.recharts.cartesian_grid(stroke_dasharray="3 3"),
            rx.recharts.x_axis(data_key="name"),
            rx.recharts.y_axis(),
            rx.recharts.tooltip(),
            rx.recharts.bar(data_key="value", fill="var(--accent-9)"),
            # Pydantic points already serialize as records; Recharts requires that record type.
            data=card.points.to(list[dict[str, str | float]]),
            width="100%",
            height=240,
        ),
        width="100%",
    )


def metric_card(card: ObjectVar[MetricCard]) -> rx.Component:
    return rx.card(rx.text(card.title), rx.heading(card.value, size="6"), width="100%")


def index() -> rx.Component:
    return rx.container(
        rx.vstack(
            rx.heading("AG-UI - Reflex evaluation", size="7"),
            rx.callout(
                "Local evaluation only. The gateway has no user authentication or thread ownership. "
                "RFQ workspace data below is synthetic, not connected to RFQ-Analyst.",
                color_scheme="amber",
            ),
            rx.text("Gateway: ", ClientState.endpoint),
            rx.hstack(
                rx.button("Connect / refresh", on_click=ClientState.connect, disabled=ClientState.is_running),
                rx.select(
                    ClientState.profile_options,
                    value=ClientState.profile_key,
                    on_change=ClientState.choose_profile,
                    placeholder="Profile key",
                    disabled=ClientState.is_running | ClientState.awaiting_input,
                ),
                rx.button("New conversation", on_click=ClientState.clear_conversation),
                wrap="wrap",
            ),
            rx.text(ClientState.selected_profile_info, size="2"),
            rx.cond(ClientState.notice != "", rx.callout(ClientState.notice)),
            rx.foreach(ClientState.task_labels, lambda label: rx.text(label, size="1")),
            rx.hstack(
                rx.vstack(
                    rx.heading("RFQ workspace (demo)", size="5"),
                    rx.hstack(
                        rx.button("Requirements", on_click=ClientState.set_view("requirements")),
                        rx.button("Report", on_click=ClientState.set_view("report")),
                    ),
                    rx.text("View: ", ClientState.workspace.view),
                    rx.select(
                        ["all", "open", "review", "approved"],
                        value=ClientState.workspace.status_filter,
                        on_change=ClientState.set_filter,
                    ),
                    rx.text("Selected row: ", ClientState.workspace.selected_row),
                    rx.cond(
                        ClientState.workspace.view == "requirements",
                        data_table(ClientState.visible_rows, selectable=True),
                        rx.card(
                            rx.heading("Cost report", size="4"),
                            rx.text("Synthetic cost overview. Use chat to request a chart or a table."),
                            data_table(ClientState.visible_rows),
                        ),
                    ),
                    rx.checkbox(
                        "Allow validated agent UI commands (local demo extension)",
                        checked=ClientState.accept_ui_commands,
                        on_change=ClientState.toggle_ui_commands,
                    ),
                    rx.cond(ClientState.ui_error != "", rx.callout(ClientState.ui_error, color_scheme="red")),
                    width="45%",
                    min_width="320px",
                ),
                rx.vstack(
                    rx.heading("Agent conversation", size="5"),
                    rx.text("Demo prompts: select RU-002; filter review; report; chart; table; metric.", size="2"),
                    rx.scroll_area(
                        rx.vstack(
                            rx.vstack(rx.foreach(ClientState.messages, chat_message), role="log", width="100%"),
                            rx.foreach(ClientState.workspace.tables, table_card),
                            rx.foreach(ClientState.workspace.charts, chart_card),
                            rx.foreach(ClientState.workspace.metrics, metric_card),
                            width="100%",
                        ),
                        height="55vh",
                        width="100%",
                    ),
                    run_status_bar(ClientState),
                    rx.cond(ClientState.error != "", rx.callout(ClientState.error, color_scheme="red")),
                    rx.cond(
                        ClientState.awaiting_input,
                        rx.form(
                            rx.vstack(
                                rx.text("Agent needs a string clarification. Use the answer field below."),
                                rx.input(
                                    name="answer",
                                    placeholder="Clarification answer",
                                    required=True,
                                ),
                                rx.button("Answer", type="submit"),
                            ),
                            on_submit=ClientState.submit_answer,
                            reset_on_submit=True,
                        ),
                        rx.form(
                            rx.hstack(
                                rx.text_area(
                                    name="message",
                                    value=ClientState.draft,
                                    on_change=ClientState.set_draft,
                                    placeholder="Message to the selected profile",
                                    required=True,
                                    width="100%",
                                ),
                                rx.button(
                                    "Send",
                                    type="submit",
                                    disabled=rx.cond(ClientState.online, False, True) | ~ClientState.can_send,
                                ),
                                rx.button(
                                    "Stop",
                                    type="button",
                                    on_click=ClientState.cancel_run,
                                    disabled=~ClientState.is_running,
                                ),
                                width="100%",
                            ),
                            on_submit=ClientState.submit_message,
                            reset_on_submit=True,
                            width="100%",
                        ),
                    ),
                    rx.text("Toolkit custom events (transient)", weight="bold"),
                    rx.foreach(ClientState.event_log, lambda text: rx.code_block(text, width="100%")),
                    width="55%",
                    min_width="320px",
                ),
                align="start",
                wrap="wrap",
                width="100%",
                spacing="6",
            ),
            width="100%",
            spacing="4",
        ),
        max_width="1440px",
        padding="24px",
    )


app = rx.App()
app.add_page(index, title="AG-UI Reflex client")
