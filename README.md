# agui-client: Reflex AG-UI evaluation

Standalone Python variant of [auip-client](../auip-client/README.md), using
[reflex-agentkit](https://github.com/ecrespo/reflex-agentkit) rather than React /
assistant-ui. The upstream name is **reflex-agentkit**, not reflex-agentic.
It is pinned to commit `99abd2db23928ef29b55b4c505daa611ad36528a` (version 0.2.0,
MIT, upstream classifies it as pre-alpha). The resolved dependencies are locked
in [uv.lock](uv.lock); Reflex 0.10.x requires Python 3.12 or 3.13 here.

This is an evaluation, not a port of RFQ-Analyst or a production-ready service.
See the [RFQ migration study](../rfq-analyst/docs/studies/reflex_agui_migration.md).

## Connect to genai-tk

Start the gateway from your configured genai-tk application:

```bash
cd path/to/your-genai-tk-app
uv run cli ag-ui serve --host 127.0.0.1 --port 8000
```

Then run this separate project:

```bash
cd agui-client
uv sync
AGUI_SERVER_URL=http://127.0.0.1:8000 uv run reflex run --frontend-port 3000 --backend-port 8001
```

Open http://localhost:3000 and click **Connect / refresh**, choose a discovered
profile **key**, and send a message. Agentkit manages streaming and provides tool
cards and status. A small custom transcript renders text/reasoning, with raw HTML
disabled and plain fenced code blocks: the default Reflex 0.10 markdown code
renderer was observed to call a theme hook conditionally inside the message loop,
triggering React hook-order errors as streamed assistant messages appeared.
Toolkit `artifact`, `todos`, `subagent` and
`usage` events appear in the transient custom-event log as text, not executable
content. Tasks are shown as valid harness/profile mappings; choose their profile
key manually.

`AGUI_SERVER_URL` is an operator-configured HTTP(S) base URL, including an optional
path prefix. It is intentionally not browser-editable: the Reflex backend performs
discovery and HTTP streaming, so unrestricted URLs would create an SSRF surface.
The backend never sends the token to browser state. For an authenticated reverse
proxy, configure `AGUI_BEARER_TOKEN` in the process environment and use HTTPS.
Never place secrets in source control. Do not expose either service publicly:
the current gateway has no authentication or thread ownership, and this Reflex
evaluation has no login layer.

Enable `ag_ui.server.thread_history_enabled: true` in the application if you need
agent memory across turns and supported string-question clarifications.
Without it, the visible local transcript is **not** agent memory. The adapter
sends only the last user message and lets the gateway own history, because a
full SDK transcript cannot initialize a gateway thread. Shared state, frontend
tools and context are deliberately omitted; they are rejected by the gateway.
The answer field supports a single string interrupt, not action approvals.
**New conversation** resets local chat, workspace and deduplication. Stop cancels
delivery, not necessarily server execution; a server thread may stay busy.
After a failure/cancel, start a new conversation rather than assuming safe retry.

## Exercise LLM-style UI control without an LLM

Run the **scripted** fixture instead of the gateway:

```bash
cd agui-client
uv sync --group demo
uv run --group demo uvicorn agui_client.demo:app --host 127.0.0.1 --port 8000
# Another terminal:
AGUI_SERVER_URL=http://127.0.0.1:8000 uv run reflex run --frontend-port 3000 --backend-port 8001
```

Connect, enable **Allow validated agent UI commands**, then send:

```text
select RU-002; filter review; report; chart; table; metric
```

The requirement is selected by stable ID, the status filter changes, the
workspace switches to its report view, and a table, Recharts bar chart and metric
card appear in the conversation panel. These cards are appended to the current
transcript area, not positioned within a specific historical assistant message.
The report switch is a workspace view, not browser URL navigation. Click rows,
filters and view buttons to retain manual control.

**This fixture is not an LLM integration.** It proves the HTTP/SSE, Reflex state
and component path using synthetic rows only. The real genai-tk gateway currently
does **not** emit `rfq_ui` commands or implement frontend tools/shared UI state.
Its ordinary text responses do not drive this workspace.

### Restricted extension contract

The fixture emits AG-UI `CUSTOM` with `name: "rfq_ui"`:

```json
{
  "version": 1,
  "id": "unique-event-id",
  "commands": [
    {"kind": "select_row", "row_id": "RU-002"},
    {"kind": "set_filter", "status": "review"},
    {"kind": "navigate", "view": "report"},
    {"kind": "chart", "title": "Cost", "points": [{"name": "RU-002", "value": 28000}]},
    {"kind": "table", "title": "Rows", "rows": [
      {"id": "RU-002", "name": "Cloud operations", "status": "review", "cost": 28000}
    ]},
    {"kind": "metric", "title": "Total EUR", "value": "28000"}
  ]
}
```

[protocol.py](agui_client/protocol.py) defines a Pydantic discriminated union:
allowlisted views/filters, existing row IDs, bounded cards and finite numeric data.
A batch applies atomically; invalid commands are displayed as errors. Replayed IDs
are ignored only for identical content; conflicting reuse is rejected.
No Python/JavaScript, arbitrary HTML, external routes or generic component code
is evaluated. Opt-in is off by default. An agent can be connected later through
a validated backend tool/event bridge; that is **proposed**, not implemented here.
Production needs domain authorization, server acknowledgements, revisions,
tenant scope, audit logs, and user-override/conflict semantics.

## Parity with the React client

| Feature | Evaluation |
|---|---|
| Health / profiles, model and harness metadata | Implemented |
| Task catalog | Valid mappings displayed; manual profile selection |
| Streaming chat, reasoning and tool cards | Agentkit state/tools/status, safe custom transcript |
| String clarification during an active conversation | Adapter and answer field |
| New conversation / stop | Implemented, with gateway cancellation caveat |
| Artifacts, plans, delegation, usage | Text event log, not specialized panels |
| Server history listing/reopening | Not implemented |
| Thread uploads/downloads | Not implemented |
| Browser prompt history | Not implemented; no prompt local-storage persistence |
| Agent-driven selection/filter/report/cards | Synthetic custom-event demo only |
| A2UI / MCP Apps | Not implemented by agentkit or this client |

## Checks

```bash
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run reflex export --frontend-only --no-zip
```

The tests cover the gateway request shape, URL validation, atomic command
validation and actual agentkit HTTP/SSE parsing against the ASGI fixture.
The export compiles the real Reflex frontend. No live model/API key is needed.

An optional integration test connects to an **actual** genai-tk gateway. Configure
its `eval_test` profile with your application's fake-provider model ID first
(the test refuses real models), start the gateway, then run:

```bash
AGUI_TEST_GATEWAY_URL=http://127.0.0.1:8000 uv run pytest -q
```

### Evaluation results (2026-12-30)

- 23 tests passed with the live fake-model gateway enabled; the default run
  passes 22 tests and skips that optional integration.
- Ruff lint/format, full ty checking and production frontend export passed.
- A fresh browser exercised two consecutive turns: selected `RU-002`, filter
  `review`, report view, one chart, two tables (workspace plus chat), and two
  metric cards. No new browser console or page errors were emitted during
  that interaction. Manual view override was also verified.
- Form submissions read current form data rather than a debounced state value;
  a regression test protects against accidentally resending the previous prompt.

These results validate the prototype, not production RFQ behavior, real-model
UI-command reliability, multi-user isolation, or performance. Do not run
`reflex export` while a development server is using the same checkout: export
rewrites the generated frontend environment and can change its backend URL.
