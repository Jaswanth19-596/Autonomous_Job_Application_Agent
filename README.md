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

### Resume source

To switch resumes, add the new PDF to `user/` and set `resume.pdf_path` in
`config.yaml` to its filename, for example `resume_ai.pdf`. You can also enter
a project-relative path such as `resumes/resume_ai.pdf`. Restart any running
application or outreach worker to load the new setting. Both workflows default
to `user/resume.pdf`.

Text is extracted from the selected PDF with Poppler's `pdftotext` on `PATH`.
On macOS, install Poppler with `brew install poppler`. The PDF needs selectable text.

### Application logging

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

- `mcp_client.py`: the workflow's entry point; starts sessions, returns tools,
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

The application and outreach workers use separate dedicated Chrome profiles.
After each job, the worker closes tabs opened during that job, including on
workflow errors. Tabs already open at job start stay open. Login and CAPTCHA
pauses keep the job's tabs available, and workers reuse their Chrome sessions
between jobs. Use your regular Chrome window for personal browsing.
