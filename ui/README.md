# Job desk — React UI

An independent React + JavaScript frontend built with Vite. All UI code, styles,
configuration, and dependencies live in this folder. No Python modules, database
files, or agent internals are imported by the browser.

## Run

Use Node 22.12+ or Node 24:

```sh
cd ui
npm ci
npm run dev
```

`npm run build` produces `ui/dist`. `npm test` checks URL validation. The local
server binds to 127.0.0.1, not the network.

## Current behavior

With no API URL configured, this is a browser-local draft queue. Users can paste
multiple URLs, skip duplicates, search/filter, inspect listings, and remove pending
jobs. Drafts are saved in this browser's localStorage, not the application's SQLite
database or Excel files. Clearing site data removes drafts. No sample jobs are
inserted. Applying is disabled; no fake submissions or agent execution occur.

Adding links never starts an application. In connected mode the user selects
pending jobs and explicitly confirms before starting applications.

## Application boundary

`src/api/jobs.js` is the only transport/storage adapter. Components call this
adapter rather than accessing backend implementation details. To connect a
separate HTTP service, copy `.env.example` to `.env.local`, set
`VITE_API_BASE_URL=http://127.0.0.1:8000/api`, and restart Vite.

The following contract is proposed, **not implemented by the Python app yet**:

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| GET | `/jobs` | — | `{ "jobs": [...] }` |
| POST | `/jobs` | `{ "urls": ["https://..."] }` | `{ "added": 1 }` |
| DELETE | `/jobs/:id` | — | 204 |
| POST | `/applications` | `{ "job_ids": [1,2] }` | 202 with JSON acknowledgement |
| POST | `/jobs/:id/response` | `{ "response": "..." }` | 200 with JSON acknowledgement |

Jobs use the existing schema fields: `id`, `url`, `title`, `company_name`, `status`,
`created_at`, `location`, `salary`, `description`, `reason`, and `current_node`.
A service may expose `running` and `needs_input` as view statuses plus a `question`
for human input; these are not additions to the existing database CHECK constraint.
Connected mode refreshes every five seconds. An unavailable API displays an error
and does not fall back to browser storage. Drafts are not automatically uploaded
when switching to connected mode.

The backend must enforce URL validation, deduplication, authorization, and allowed
state transitions itself. Browser validation is only immediate user feedback.
For cross-origin development, allow the exact UI origin and credentials. Cookie
sessions require backend CSRF/origin protection. Never place secrets in `VITE_`
variables because they are shipped to the browser.

## Structure

- `src/App.jsx`: queue view and UI interactions.
- `src/components/`: URL entry and job-details dialog.
- `src/api/jobs.js`: API and local-draft adapters.
- `src/lib/jobs.js`: display helpers and input validation.
- `src/styles.css`: responsive visual styling.
