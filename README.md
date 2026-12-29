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

To switch resumes, add the new PDF to `user/` and set `paths.resume_path` in
`config.yaml` to its project-relative path, for example `user/resume_ai.pdf`.
Restart any running application or outreach worker to load the new setting.
The configured default is `user/resume.pdf`.

The same `paths` section configures the user profile, job database, and LangGraph
checkpoint database. Relative paths are resolved against the project root.

Text is extracted from the selected PDF with Poppler's `pdftotext` on `PATH`.
On macOS, install Poppler with `brew install poppler`. The PDF needs selectable text.

### Application logging

Application logging and terminal progress remain independent. `JOB_AGENT_LOG_LEVEL`
controls file logging; `JOB_AGENT_VERBOSE_TOOL_LOGS` controls terminal tool panels.
Run regression checks with `uv run python -m pytest -q`.

### Telegram replies for application prompts

1. Create a dedicated bot with [@BotFather](https://t.me/BotFather). Open a private
   chat with your new bot and send `/start`.
2. Add `TELEGRAM_BOT_TOKEN` to `.env`. From the project directory, run this command
   before starting the worker to find your private chat ID.

   ```sh
   uv run --env-file .env python - <<'PY'
   import os
   import httpx

   token = os.environ["TELEGRAM_BOT_TOKEN"]
   data = httpx.post(
       f"https://api.telegram.org/bot{token}/getUpdates",
       json={"allowed_updates": ["message"]},
   ).json()
   if not data.get("ok"):
       detail = data.get("description", "Unknown API error").replace(token, "[redacted]")
       raise SystemExit(detail)
   chat_ids = set()
   for update in data["result"]:
       chat = update.get("message", {}).get("chat", {})
       if chat.get("type") == "private":
           chat_ids.add(chat["id"])
   if not chat_ids:
       raise SystemExit("Send a fresh message to your bot's private chat and run this again.")
   for chat_id in sorted(chat_ids):
       print(chat_id)
   PY
   ```

3. Set `TELEGRAM_CHAT_ID` in `.env` to that ID and restart `uv run apply_workflow.py`.
   The bot handles jobs for the `chat.user_id` configured in `config.yaml`. Run a
   single application worker per bot token so one process polls for replies.

When a job needs input, reply directly to the bot's message to resume that job.
For a manual browser step, complete it in the worker's browser before replying.
The deadline is `workflow.human_input_timeout_seconds` in `config.yaml` (300
seconds by default). On expiry the workflow uses its existing recovery rules.
Leave both Telegram settings unset to use the terminal and macOS notifications.

Other LangGraph clients receive the prompt and `timeout_seconds` in the interrupt
payload and can resume with `{"human_input_timed_out": true}` on expiry.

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
- `gmail_auth.py`: one-time Gmail OAuth authorization and loading the saved credentials.
- `gmail_mcp.py`: connects to Google's official Gmail MCP server over Streamable HTTP.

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

### Google Gmail MCP

The application and outreach workers connect to
`https://gmailmcp.googleapis.com/mcp/v1`. They use Gmail for message lookup and
unsent outreach drafts.

1. Follow [Google's Gmail MCP setup](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server).
   Enable **Gmail API** and **Gmail MCP API** and select **Use this client for an
   AI-powered agent** on the OAuth client. For one personal Gmail account,
   Google's personal setup can create a Desktop app OAuth client.
2. Put that client's ID and secret in `.env` as `GOOGLE_CLIENT_ID` and
   `GOOGLE_CLIENT_SECRET`.
3. Authorize on your local machine with `uv run python -m mcp_connection.gmail_auth`.
   For a Web application client, register `http://localhost:8085/` as an authorized
   redirect URI and add `--web` to the command.

The command requests offline access and saves the OAuth token to
`user/gmail_token.json` by default. The workers refresh access tokens in memory.
Docker Compose mounts the saved token read-only into `apply_workflow`.
`JOB_AGENT_GMAIL_TOKEN_PATH` can select a different host token file.

The background workers support calls that Google allows without an interactive
approval. If Google requires approval for a call, the tool reports that requirement.
