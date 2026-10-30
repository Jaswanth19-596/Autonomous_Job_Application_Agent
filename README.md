OpenCode Go requests identify this application as `jobapplicationagent/0.1.0`
and send the LangGraph conversation's `configurable.thread_id` in
`x-opencode-session` on tool and structured-output calls.

### Jobright search tool

`agent.py` calls `get_jobright_jobs(count=10, position=0)` to get junior AI/ML
jobs with the configured filters. The tool reads `JOBRIGHT_COOKIE` from `.env`
and returns only database listing fields directly to the agent. It writes no
files. The agent can pass returned `url` values to `add_to_job_queue`.
For another page, increment `position` by `count`, not the filtered result length.
`description` contains Jobright's job summary; missing optional fields are null.
Entry level is requested through Jobright's `seniority: [2]` filter, with no local
junior/senior keyword checks.

`app.py` creates a new thread ID for each run. Set `JOB_AGENT_THREAD_ID` to the
existing ID when continuing a conversation. LangGraph Studio and other graph
callers must provide a stable `configurable.thread_id`; use a different ID for
each new conversation. IDs must contain printable ASCII characters without
spaces. Direct callers of the model factories in `nodes.py` can pass
`config={"configurable": {"thread_id": "your-conversation-id"}}` explicitly.

### Metrics from LangSmith

The CLI runner splits execution after job dispatch and browser cleanup, attaching
`job_id` to each job's top-level run. Human resumes keep the
same job identity and create another trace. Nodes no longer accumulate counters,
estimate model prices, or write metric columns into workbooks.

`utilities/langsmith_metrics.py` fetches roots by job metadata, then fetches all
runs by trace ID. It groups descendants under their direct root child (the graph
node), counts LLM/tool runs, and stores tokens, cost, start/end timestamps,
execution status, and errors. Any child error marks the node aggregate as `error`,
even if a later retry succeeds. Missing usage/cost remains SQL `NULL`.

Metrics live in SQLite at `data/application_metrics.db`; override with
`JOB_AGENT_METRICS_DB`. `application_metrics` has one row per `(job_id, node_name)`;
`jobs` stores the root-total cost. This jobs table is a metrics summary; business
job details and status remain in the existing workbook. Refreshes replace each
job's rows in a single transaction, so importing again does not double-count.

Enable LangSmith tracing and configure its API key as usual. Project selection is
`LANGSMITH_PROJECT`, then `LANGCHAIN_PROJECT`, then `JobApplicationAgent`.
After each job segment the runner flushes traces, retries for a stable snapshot,
and imports metrics in a worker thread. Import errors are logged and saved in
`pending_metrics`; they never fail an application. Retry pending work with:

```bash
uv run python -m scripts.collect_metrics
uv run python -m scripts.collect_metrics --job-id JOB_ID
```

Collect before your LangSmith retention window expires. Two stable snapshots
reduce upload races but cannot guarantee that delayed pricing has finished;
rerun the job import to refresh unknown costs. Refreshing after traces expire
cannot reconstruct expired history. Automatic boundaries apply to `app.py`;
Studio/direct graph callers must use `invoke_job_segments` with the same
`interrupt_after` boundaries to get automatic per-job collection.

The explicit one-time reset is `uv run python -m scripts.reset_metrics`. It clears
metric values in local `data/*.xlsx` workbooks, legacy
checkpoint metric fields, dedicated metric logs, and the metrics database. It
preserves job records and LangSmith source traces. Do not run it during a job.

Application logging and terminal progress remain independent. `JOB_AGENT_LOG_LEVEL`
controls file logging; `JOB_AGENT_VERBOSE_TOOL_LOGS` controls terminal tool panels.
Run regression checks with `uv run python -m pytest -q`.

### Timed human intervention

When running `app.py`, application intervention prompts display a 1:00 countdown.
Replies submitted before the deadline are used normally. After 60 seconds without
an answer, questions return to the agent for a best reasonable inference from the
available profile and job context. These inferences are not saved as confirmed
user answers. Unresolved blockers (including CAPTCHA and login/security issues)
are recorded through the normal status update, and processing moves to the next
job. A repeated timed-out question also moves on instead of retrying indefinitely.
Initial conversation prompts remain untimed.

Other LangGraph clients must implement the countdown and automatic resume:
intervention payloads include `timeout_seconds: 60`; resume with
`{"human_input_timed_out": true}` on expiry. LangGraph Studio does not run the
command-line input handler.

### Local job workbooks

The agent reads and writes Excel files directly in `data/`:

- `pending_jobs.xlsx`: queued job URLs.
- `applied_jobs.xlsx`: job details and application status.
- `invalid_jobs.xlsx`: rejected jobs and their reasons.

The existing local files are the source of truth. Workbook operations require no
cloud authentication or synchronization. Keep one writer active and avoid editing
a workbook while the agent is saving it. Rejected jobs are saved before their
pending entries are removed, so a failed save does not discard the queued job.

### Chrome DevTools MCP

MCP code is grouped by responsibility in `mcp_connection/`:

- `mcp_manager.py`: the workflow's entry point; starts sessions, returns tools,
  resets the browser, and stops sessions. Each background task opens and closes
  its own session so MCP's async context stays in the same task.
- `config.py`: environment settings, project paths, and Chrome server arguments.
- `chrome.py`: compatible Node discovery and dedicated Chrome startup/shutdown.
- `stdio.py`: Chrome's MCP connection, workspace roots, and startup diagnostics.
- `gmail_auth.py`: saved OAuth credentials, refresh/login, and Gmail server launch
  configuration. Both the manager and Gmail server use this module directly.
- `gmail_server.py`: the local MCP tools that call Gmail's REST API.

The manager supports `chrome` and `gmail`. The unused SQLite MCP entry has been
removed; database access continues through the application's existing tools.

The agent uses Chrome DevTools MCP for navigation, page inspection, form filling,
submission verification, and extension actions. All tools exposed by the
configured Chrome MCP server are available; there is no one-tool allowlist.
Playwright MCP and its prompt adapter have been removed. The old
`JOB_AGENT_BROWSER_MCP` setting is no longer used.
The existing `JOB_AGENT_NODE_BINARY` and `JOB_AGENT_CHROME_*` settings still apply.
The Python Playwright library remains an internal helper for graceful Chrome
shutdown over CDP; it does not provide the agent's tools.

After each job's final outcome is saved, the workflow stops the browser MCP
session and gracefully exits the dedicated Chrome instance. The next job
reopens Chrome when it first needs browser tools, using the same profile to
preserve saved logins. Chrome also closes after the final job. Login/CAPTCHA pauses keep the browser open.
Only the configured dedicated debugging endpoint is closed; do not point it
at your everyday browser. Shutdown failures stop the batch before the next job.
