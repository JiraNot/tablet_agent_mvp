# Local bridge REST contract — v0.1

`http://127.0.0.1:8765`. All endpoints other than `GET /health` require `Authorization: Bearer <device_token>`. CORS is deliberately not enabled.

| Method | Endpoint | Result |
|---|---|---|
| GET | `/health` | service health without credentials (`{ok, service, version, runtime}`) |
| GET | `/v1/projects` | locally available workspaces |
| POST | `/v1/projects` | `{name, git_url?}`, create/clone |
| GET | `/v1/projects/{name}/files?path=.` | safe directory list with a `downloadable` flag per entry |
| POST | `/v1/projects/{name}/files` | Manage an entry with `{action, path, name?}`. Actions are `create_file`, `create_folder`, `open_env`, `rename`, and `delete` |
| GET | `/v1/projects/{name}/file?path=.env` | raw small file content |
| GET | `/v1/projects/{name}/file/download?path=build%2Fapp.apk` | stream an individual workspace file as an attachment after bearer or browser-session authentication |
| PUT | `/v1/projects/{name}/file?path=.env` | `{content}` atomic write |
| GET | `/v1/tasks?project={name}` | task history |
| POST | `/v1/tasks` | `{project,prompt,mode:"plan|build",agent?:"codex|claude|opencode",model?:string,task_id?:string}` (continues existing session when `task_id` is passed) |
| GET | `/v1/agents` | supported CLI adapters, binary availability & capabilities |
| GET | `/v1/tasks/{uuid}` | persisted status and verification |
| GET | `/v1/tasks/{uuid}/events?after=N` | next 120 ordered events + `{has_more, gap_detected, min_seq}` |
| GET | `/v1/tasks/{uuid}/approvals` | pending and resolved tool approvals |
| POST | `/v1/tasks/{uuid}/archive` | `{archived: true|false}` moves a finished conversation to or from the archive |
| DELETE | `/v1/tasks/{uuid}` | delete a finished conversation and its events and approvals |
| POST | `/v1/tasks/{uuid}/approvals/{id}` | `{decision:"allow|deny"}`, resolve approval |
| POST | `/v1/tasks/{uuid}/browser/continue` | `{request_seq:int}`, acknowledge a browser request as the user and submit a follow-up to the same conversation |
| POST | `/v1/tasks/{uuid}/question` | `{request_seq:int, choice:int}`, `{request_seq:int, answer:string}`, or `{request_seq:int, cancel:true}` |
| GET | `/v1/approvals/pending` | live pending requests across projects, including `project`, `agent`, and `mode` |
| POST | `/v1/tasks/{uuid}/cancel` | stop process, terminal task state |
| GET | `/v1/diagnostics/device` | latest submitted Android client report, or `{"report":null}` |
| POST | `/v1/diagnostics/device` | replace the latest Android client report after the user opts to send it |
| GET | `/v1/settings` | runtime opt-in flags (`{codex_proot_sandbox_bypass, codex_use_app_server}`) |
| PUT | `/v1/settings` | update runtime opt-in flags (`{codex_proot_sandbox_bypass?:bool, codex_use_app_server?:bool}`) |
| GET | `/v1/settings/secrets` | masked server-side secret status (`{keys:{KEY:{configured,hint}}, github_user, github_email, coolify_url}`, never returns raw secrets) |
| PUT | `/v1/settings/secrets` | save server-side secrets (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `GITHUB_TOKEN`, `COOLIFY_TOKEN`) & identity (`GITHUB_USER`, `GITHUB_EMAIL`, `COOLIFY_URL`) |
| GET | `/v1/github/repos` | list authenticated user's GitHub repos via server `GITHUB_TOKEN` |
| GET | `/v1/server/auth-status` | CLI & GitHub authentication status (`codex`, `claude`, `agy`, `github`) |
| POST | `/v1/projects/{name}/export` | `{include_env?:bool}`, export workspace to standalone .zip archive |
| POST | `/v1/projects/import` | `{zip_path, name?}`, import/restore workspace from .zip archive |
| POST | `/v1/projects/{name}/attachments` | `{filename, data_b64}`, binary attachment streamer up to 25 MB |
| GET | `/v1/projects/{name}/apks` | list discovered `.apk` builds in workspace, newest modification time first. Entries include `version_name` and/or `version_code` when readable in the APK manifest |
| GET | `/v1/projects/{name}/memory` | read the Hermes ledger as Markdown (`path`, `content`) and lists of entries (`proven_patterns`, `past_fixes`, `known_pitfalls`). A missing ledger returns empty content and lists. |
| DELETE | `/v1/projects/{name}` | safely stop preview/terminal and delete workspace |
| POST | `/v1/projects/{name}/rename` | `{new_name}`, rename project and update task history |
| GET | `/v1/projects/{name}/search?q=...` | fast workspace text grep (capped at 200 matches, redacting secrets) |
| GET | `/v1/projects/{name}/git/status` | workspace git status including `upstream`, `ahead`, `behind`, and `can_push_to_upstream`. Counts compare with the local tracking ref without fetching and are null when unavailable Includes optional `origin_tracking` and `github_auth_configured`. |
| POST | `/v1/projects/{name}/git/pull` | Fetch and merge the requested remote branch into the checked-out branch. Keeps existing commits and reports merge conflicts for resolution. |
| GET | `/v1/projects/{name}/git/diff` | unified git diff of uncommitted changes |
| POST | `/v1/projects/{name}/git/commit` | `{message}`, audit-trailed manual commit |
| POST | `/v1/projects/{name}/git/rollback` | discard uncommitted changes back to HEAD checkpoint |
| GET | `/v1/projects/{name}/git/branches` | list local git branches, current branch, and remotes |
| POST | `/v1/projects/{name}/git/checkout` | `{branch, create?:bool}`, switch or create branch |
| POST | `/v1/projects/{name}/git/push` | `{remote:"origin", branch?}`, push with GITHUB_TOKEN (no force-push) |
| POST | `/v1/projects/{name}/git/checkpoint` | `{label?}`, create automated pre-apply snapshot commit |
| GET | `/v1/projects/{name}/preview` | local process state/url, stack type, and live output logs |
| POST | `/v1/projects/{name}/preview/start` | run dev server (Node/Vite, Monorepo, Python, or Static HTML) |
| POST | `/v1/projects/{name}/preview/stop` | terminate dev process |
| POST | `/v1/projects/{name}/terminal/start` | `{cols?, rows?}`, spawn Linux PTY session (`/bin/sh` or `/bin/bash`) |
| POST | `/v1/projects/{name}/terminal/input` | `{data}`, write raw keystrokes/control characters to PTY master fd |
| GET | `/v1/projects/{name}/terminal/poll?after=N` | incremental terminal output chunks with cursor sequence |
| POST | `/v1/projects/{name}/terminal/resize` | `{cols, rows}`, update PTY window size via `TIOCSWINSZ` |
| POST | `/v1/projects/{name}/terminal/stop` | cleanly kill running PTY terminal process |
| GET | `/v1/projects/{name}/instructions` | get AGENTS.md or CLAUDE.md instructions content |
| PUT | `/v1/projects/{name}/instructions` | `{content}`, update project AGENTS.md instructions |

Local-only port 8765; preview default port 3000 (Next) or 5173 (Vite). A project might require custom scripts/ports. No remote API and no external shell command endpoint.

File downloads accept project-relative paths and stream regular files, including binaries larger than the quick editor limit. The bridge blocks internal paths, environment and credential file names, and paths outside the project. Browser clients use the authenticated session cookie established by `POST /v1/auth/session`.

States: `QUEUED`, `PLANNING`, `WAITING_APPROVAL`, `EXECUTING`, `VERIFYING`, `REPAIRING`, `PLANNED`, `COMPLETED`, `NEEDS_VERIFICATION`, `FAILED`, `CANCELLED`, `BLOCKED_SETUP`, `INTERRUPTED`.

Build verification detects package scripts and Python tests. Projects with `bridge/tests/test_*.py` use `python3 -m unittest discover -s bridge/tests -v`. When no supported verifier is found, the task reports `NEEDS_VERIFICATION` with instructions to add a build or test script or a Python suite.

## Endpoint Details

### Conversation history

`GET /v1/tasks?project={name}` lists unarchived conversations. Add `archived=true` for archived conversations. Archived history remains readable. Restore an archived conversation before sending a follow-up. Archive and delete return HTTP 409 for nonterminal tasks. Deleting a conversation does not remove project files.

Send `queue_if_busy: true` with an existing `task_id` to queue a follow-up while that conversation is running. The accepted response includes `queued: true` and the task includes `queued_count`. The Bridge starts queued turns in order after a completed or failed turn. Questions, browser requests and shared Preview handoffs pause the queue. Cancellation, setup failure and Bridge restart preserve pending messages for the user to resume.

- `GET /v1/tasks/{uuid}/queue` returns ordered `items` with `id`, `prompt`, `mode`, `agent`, `can_steer` and `steering`, plus `can_run` and `can_enable_app_server`. A user can enable app-server for future Codex turns through the existing `PUT /v1/settings` flag.
- `PUT /v1/tasks/{uuid}/queue/{id}` accepts `{prompt}` to edit a pending message in place. Its order and execution settings are retained.
- `POST /v1/tasks/{uuid}/queue/{id}` starts steering a text-only queued message into an active Codex app-server turn of the same mode. Pass an optional `prompt` to save the edited text and reserve it for steering in the same operation. The item leaves the queue after Codex acknowledges it. If Codex rejects the request, the text saved for steering stays queued.
- `DELETE /v1/tasks/{uuid}/queue/{id}` removes one queued message and returns the updated queue. If that message is awaiting a steering acknowledgment, the request returns `409`.
- Older Bridge versions omit `supports_edit_and_steer` and `supports_delete_item` from `GET /v1/tasks/{uuid}/queue`. Clients use those flags to display the new actions.
- `POST /v1/tasks/{uuid}/queue` starts the oldest pending message in an idle conversation. It respects the same interaction and project build guards.
- `DELETE /v1/tasks/{uuid}/queue` clears pending messages. Editing or clearing a message while it is being sent to Codex returns HTTP 409.

### Approval inbox

The authenticated inbox lists requests oldest first for tasks actively awaiting a decision. It omits requests that expired, were resolved, or lost their worker. Clients use the existing task-scoped decision endpoint. The first completed decision is returned on repeats. An expired or no-longer-active pending request cannot be approved. Targets are redacted and bounded for display. Branch and environment are only available when the underlying request identifies them.

### Coolify reports in chat

Sending `/coolify` or a supported standalone deployment status question through `POST /v1/tasks` produces a read-only report for the selected project. The Bridge uses its configured Coolify connection and the project's saved application link. It retrieves the latest deployment and identifies common build failures using known log patterns. The `coolify_report` task event contains plain text with the deployment status and fixed diagnostic messages. It never contains raw log text. Reports use the normal task event stream and do not launch an agent or a deploy. Other prompts retain the normal agent flow.

File management paths are relative to the project. Creation requires an existing parent and rejects existing names with HTTP 409. `open_env` creates an empty `.env` if needed and returns its path without reading or replacing an existing file. For `rename`, supply a single new basename in `name`. `delete` accepts regular files and empty folders. Management operations reject symbolic links, internal paths, and registered repository roots. Protected files such as `.env` cannot be renamed through this endpoint. The text editor uses the existing GET and PUT routes.

### 1. Binary Attachment Upload Pipeline
- **`POST /v1/projects/{name}/attachments`**
  - **Payload:** `{"filename": "spec.png", "data_b64": "<base64_string>"}`
  - **Constraints:** Up to 25 MB decoded binary payload (36 MB base64). Path traversal blocked.
  - **Destination:** `.agents/attachments/<filename>`
  - **Response:** `{"ok": true, "path": ".agents/attachments/<filename>", "size": <bytes>}`

The authenticated `GET /v1/agents` response includes `supports_image_input` per agent. Codex reports `true`. Other adapters report `false`. A missing field means the Bridge has not advertised this capability. This describes Bridge routing support for the adapter, independently of model or CLI availability.

Codex chat accepts `[Attachment Image: .agents/attachments/<filename>]` from Android and the existing `[Attached: .agents/attachments/<filename>]` from the browser for JPEG, PNG, GIF and WebP. Legacy Android image markers may supply just the uploaded filename. Only uploaded image files in the current project's attachment folder are accepted as image inputs. Codex receives the images on the current turn in both execution modes. Missing or invalid image attachments fail the turn with an error. Image inputs are limited to 25 MiB total per turn.

### 2. Interactive Linux PTY Terminal
- **`POST /v1/projects/{name}/terminal/start`**: Spawns `/bin/sh` or `/bin/bash` with genuine Linux PTY (`pty.openpty()`, `termios`). Payload: `{"cols": 100, "rows": 30}`.
- **`POST /v1/projects/{name}/terminal/input`**: Writes raw keystrokes/control chars (`\x03`, `\x04`, etc.) to PTY fd. Payload: `{"data": "git status\n"}`.
- **`GET /v1/projects/{name}/terminal/poll?after=N`**: Returns incremental output chunks: `{"seq": M, "data": "<ansi_text>", "running": true}`.
- **`POST /v1/projects/{name}/terminal/resize`**: Sets window dimensions via `fcntl.ioctl(fd, termios.TIOCSWINSZ, ...)`. Payload: `{"cols": 80, "rows": 24}`.
- **`POST /v1/projects/{name}/terminal/stop`**: Terminates PTY session and reclaims master/slave fds.

### 3. Git Branch Management & Push
- **`GET /v1/projects/{name}/git/branches`**: Returns `{"branches": ["main", "feat-1"], "current": "main", "remotes": ["origin"]}`.
- **`POST /v1/projects/{name}/git/checkout`**: `{"branch": "feature/x", "create": true}`.
- **`POST /v1/projects/{name}/git/push`**: Pushes branch to remote using stored `GITHUB_TOKEN`. Force-push is strictly blocked.
- **`POST /v1/projects/{name}/git/checkpoint`**: `{"label": "apply-to-file"}` creates snapshot commit prior to manual file mutations.

### 4. Full Stack Preview & Live Logs
- **`GET /v1/projects/{name}/preview`** returns the process status and the last 200 log lines. The status is `starting` until the dev server accepts a connection, `running` once it does, or `stopped` after exit.
- Multi-stack auto-detection: Vite/Next, Monorepo (`frontend/`), Python FastAPI (`uvicorn`), Flask (`flask run`), Django (`manage.py runserver`), Static HTML (`http.server`).

### 5. Git Worktrees (Multi-Agent Parallelism)
- **`GET /v1/projects/{name}/worktrees`**: Lists active worktrees in the project: `{"worktrees": [{"path": "/...", "head": "...", "branch": "feature/a", "is_base": false}]}`.
- **`POST /v1/projects/{name}/worktrees`**: Creates a new isolated worktree: `{"branch": "feature/parallel", "create_branch": true}`.
- **`DELETE /v1/projects/{name}/worktrees`**: Removes a worktree: `{"path": "/...", "force": false}`.
- **`POST /v1/projects/{name}/worktrees/prune`**: Cleans up stale worktree administrative records.

### 6. 100% Offline Local Small Language Model (SLM via llama.cpp)
- **`GET /v1/slm/status`**: Returns local llama.cpp runtime & model presence: `{"installed": true, "binary": "llama-cli", "models": ["qwen2.5-coder-1.5b-q4.gguf"], "default_model": "qwen2.5-coder-1.5b-q4"}`.
- **`POST /v1/slm/setup`**: Downloads/provisions local GGUF weights into the embedded runtime for 100% offline agent operation without cloud API keys.

### 7. MCP (Model Context Protocol) Manager & Concurrent Plan Chats
- **`GET /v1/mcp`**: Returns `{"servers": [...], "presets": [...]}` with `env` secret values masked (`"***"`).
- **`POST /v1/mcp/upsert`**: Adds or updates an MCP server (`name`, `command`, `args`, `env`, `enabled`, `description`) and syncs enabled entries to `~/.claude.json` and `~/.codex/config.toml`.
- **`POST /v1/mcp/toggle`**: Enables or disables an MCP server (`{"name": "...", "enabled": true}`) and re-syncs CLI configs.
- **`POST /v1/mcp/delete`**: Deletes an MCP server (`{"name": "..."}`) and re-syncs CLI configs.
- **Concurrent Chats (`POST /v1/projects/{name}/tasks`)**: Multiple `plan` (read-only) tasks and cross-project tasks run concurrently; only conflicting `mode == "build"` writes in the same project are blocked (`409` / queued).

### 8. Browser Web Workspace UI & Optional Remote Bridge
- **`GET /`**, **`GET /ui/`**, **`GET /ui/{asset}`**: Serves the zero-build static Web UI (`bridge/webui/index.html`, `styles.css`, `app.js`) with `X-Content-Type-Options: nosniff` and path-traversal protection (`403`/`404`). All `/v1/*` API calls from the Web UI still require `Authorization: Bearer <token>`.
- **`POST /v1/auth/session`** & **`/preview/{project}/{path}`**: Issues an `HttpOnly; SameSite=Lax` HMAC session cookie (`omnidev_session`) for authenticated requests and reverse-proxies `/preview/{project}/*` to the running dev server (`127.0.0.1:<port>`) so remote browsers over `cloudflared` can view Live Preview.
- **`GET /v1/tasks/{id}/stream?after=N`**: Server-Sent Events (`text/event-stream`) stream of `task_event` and terminal `task_status` events (supports `Bearer` or `omnidev_session` cookie).
- **`GET /v1/projects/{name}/export/download`**: Exports the project workspace and streams the `.zip` archive directly.
- **`GET /v1/projects/{name}/docker`**, **`POST /v1/projects/{name}/docker/action`** (`up` / `down` / `restart` / `pull`), **`GET /v1/projects/{name}/docker/logs`**: Inspects and manages Docker Compose stacks on the server.
- **Webhook Notifications (`PUT /v1/settings`, `POST /v1/settings/test-webhook`)**: Stores `notify_webhook_url` (masked in `GET /v1/settings` via `notify_webhook_configured` + `notify_webhook_hint`) and sends async notifications on task completion or `WAITING_APPROVAL`.
- **Server Ops (`GET /v1/server/ops`, `POST /v1/server/ops/pull`, `POST /v1/server/ops/restart`, `POST /v1/server/ops/install-android-toolchain`, `POST /v1/server/ops/install-cli`, `GET /v1/server/ops/adb`, `POST /v1/server/ops/adb/connect`, `POST /v1/server/ops/adb/install`)**: Inspects running repo/service/JDK 17/Android SDK/CLI/ADB device status, pulls updates (`git pull --ff-only`), triggers a delayed `systemctl --user restart omnidev-bridge.service`, installs JDK 17 + Android SDK 35 without `sudo`, installs CLIs (`codex`, `agy`, `claude`, `cline`, `router`), connects Wireless ADB (`ip:port`), and installs built `.apk` files onto connected devices.
- **Server-Side Secrets & GitHub Repos (`GET/PUT /v1/settings/secrets`, `GET /v1/github/repos`, `GET /v1/server/auth-status`)**: Stores API keys & tokens in `0600` server storage (`_server_secrets.json`), returns only masked hints (`...xxxx`), allows `/v1/coolify/*` to fall back to saved `COOLIFY_URL`/`COOLIFY_TOKEN`, and fetches GitHub repositories using server `GITHUB_TOKEN`.
- **Image Generation (`POST /v1/projects/{name}/images/generate` & `tablet-image` CLI)**: Generates PNG assets inside the project workspace via Codex `image_gen` or Antigravity `agy` CLI.
- **Workspace Media (`GET /v1/projects/{name}/raw?path=...`)**: Serves workspace images safely (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, `.svg`) for inline chat previews.
- **Server Binding**: Remains strictly bound to `127.0.0.1:8765` by default (`cloudflared` on the same host tunnels directly to `http://127.0.0.1:8765`, optionally protected by Cloudflare Access).
- **Android Optional Remote Bridge**: `LocalApi` defaults to `127.0.0.1:<port>` and optionally accepts a saved Remote Bridge URL + Device Token + `CF-Access-Client-Id` / `CF-Access-Client-Secret` stored in Android KeyStore (`SecureRemoteBridge`).

### 9. Projects with multiple Git repositories

- `POST /v1/projects/group` accepts `{ "name": "onetap", "projects": ["onetap-framework", "onetapai", "onetapweb_t3"] }` and returns `201` with `{ "name": "onetap", "git": false, "repositories": [...] }`. The authenticated request moves 2–10 existing standalone project directories on this Bridge into the named workspace. The names become the repository folder names. Git history, the index, and uncommitted files move together. Old conversations remain stored under their original project names and do not appear in the new workspace.
- Submit this request only after showing the destination and source folders to the user for confirmation. Busy projects, unsupported Git layouts, and name conflicts return `409`. The Bridge rolls back interrupted moves before exposing a partial workspace. Projects with absolute paths in external tooling may need their paths updated after grouping.

- `POST /v1/projects` accepts `{ "name": "shop", "repositories": [{ "folder": "frontend", "git_url": "owner/frontend" }, { "folder": "api", "git_url": "owner/api" }] }`. Supply 2–10 distinct immediate child folders and omit `git_url` at the project level. The bridge publishes the project after every clone succeeds. Existing single-repository create requests keep their behavior.
- `GET /v1/projects` and the create response include `repositories` (an array of folder names) for these projects. Files, attachments, tasks and chat history still use the project name. File paths to repositories are relative to the project, for example `frontend/src/index.js`.
- Use `/v1/projects/{project}/repos/{folder}/git/...`, `/terminal/...`, and `/preview/...` for repository tools. Their requests and responses follow the existing tool contracts. Git file paths are relative to that repository. Calling a tool on the project root without naming a repository returns `400`. Remote preview URLs use `/preview/{project}~{folder}/` with existing preview authentication.
- Agent tasks run from the project root under the configured agent permissions, with one writing task at a time. A build records verification results by changed repository. Failed verifiers return `FAILED` with the repository and exit status for a follow-up. If any changed repository lacks a supported verifier, a build with no verifier failures returns `NEEDS_VERIFICATION`. Worktrees for the whole project are unavailable because each clone has its own Git root.

### Questions in conversations

For questions, an assistant can end its reply with `USER_QUESTION: {"question":"…","options":["…"],"recommended":0,"reason":"…"}`. Options, recommendation and reason are optional. The Bridge validates the payload and emits a `user.question` event containing the question, up to six choices, and optional recommendation. The client can submit a zero-based choice index or a custom answer. A successful request consumes that event and resumes the same conversation. Cancellation consumes the request without launching a new turn. Stale requests return HTTP 409. While paused the task uses `NEEDS_VERIFICATION` with the explanation “Waiting for your answer.”

### Browser requests in conversations

An assistant message ending in `BROWSER_REQUEST: https://example.com/login` can emit a `browser.request` event. Its message is JSON containing `url` and `host`. This feature accepts HTTPS domains and plain paths without query parameters, fragments, or user information. The client displays the destination and opens it only when asked by the user. The Bridge does not visit the page.

Once the turn finishes, an explicit user confirmation can resume the same conversation with the existing agent and mode. The follow-up records that the user reported completing the step. It carries no browser session data. Requests from earlier turns and repeated confirmations return `409`. Closing the browser makes no change to the task and does not approve any pending tool action.

### Android client diagnostics

`POST /v1/diagnostics/device` accepts exactly `version_name`, `version_code`, `android_api` and `checks`. The check keys are `bridge`, `authenticated_api`, `task_events`, `browser_return`, `split_typing` and `apk_install`, each with `pass`, `fail` or `not_tested`. The last three checks are explicitly marked by the user. The Bridge adds a `report_id` and `received_at` and keeps only the latest report. The payload has no project details, task output, URLs, free-form notes, or device identifiers. Both routes require bearer authorization.

## Account login (opt-in OIDC)

- `GET /v1/auth/status` reports the active mode (`oidc`, `pairing`, or `device`), current authentication, and whether GitHub App integration is configured. An authenticated account response includes an opaque `account_id` that clients use to separate their local drafts.
- In pairing mode, `POST /v1/auth/pairing/code` requires an authenticated workspace session and issues a code valid for five minutes. `POST /v1/auth/pairing/redeem` accepts `{code, client:"web|android"}` once. A browser receives a Secure HttpOnly cookie and Android receives its own Bridge bearer session. Provision the first code from the WSL server terminal.
- `GET /auth/login` starts browser login. `GET /auth/callback` consumes the provider response. Web sessions use a secure HttpOnly cookie. Cookie-authenticated API writes require the configured public Origin.
- `POST /v1/auth/android/start` accepts a SHA-256 `challenge` and returns an HTTPS authorization URL. Android opens it in the browser. The verified App Link `/auth/android/callback` returns a one-time grant. `POST /v1/auth/android/exchange` exchanges `grant` and `verifier` for an expiring Bridge bearer session.
- `GET /v1/auth/sessions` lists sessions for the current account; `DELETE /v1/auth/sessions/{id}` revokes one; `POST /v1/auth/logout` revokes the current session.
- OIDC mode authorizes explicitly listed provider subjects as trusted operators of the shared workspace. It disables shared device-token access and same-origin preview proxying. Use an isolated test Bridge for migration before changing the live login mode.
- In account mode, `GET /v1/projects/{project}/preview/access` (or the repository-scoped variant) returns a single-use entry URL on the separately configured preview hostname. That hostname accepts only preview access and proxy traffic. A preview session is bound to one active account session and one repository.
- Authenticated `GET /v1/auth/github` returns the configured GitHub App installation URL. Account-mode push requires an existing GitHub repository whose ID is explicitly allowed on the Bridge and selected in the GitHub App installation. Each push requests a separate installation grant restricted to that repository and Contents write. Account-mode create-and-push returns 403.
- Single-owner Bridge deployments can set `TABLET_GITHUB_PAT_REPOSITORIES` to a comma-separated repository allowlist. In this mode the saved Bridge PAT authenticates repository listing, clone, fetch, pull, push, and PR creation. Client-supplied Git tokens have no effect. The PAT mode reports `github_pat: true` from `GET /v1/auth/status` and `github_auth_provider: "bridge_pat"` in Git status. Repositories outside the allowlist and create-and-push return 403. In Build chat, `/git push [repository-folder]` uses this same connection after a task approval.
- In Bridge PAT mode, `POST /v1/projects/{name}/git/fetch` and the equivalent repository-scoped route accept `{remote?, branch?}` and fetch the selected branch (or remote HEAD when omitted). Fetch does not merge the working tree. Pull fetches with the same connection, then merges locally.

### Run & Preview

- `GET /v1/projects/{project}/run-preview` returns saved `profiles`, per-repository preview status under `repositories`, and the latest `run` or null.
- `PUT /v1/projects/{project}/run-preview` replaces the project's saved profiles. Send `{"profiles":[{"name":"Local stack","services":[{"repository":"api","health_path":"/health","after":[]},{"repository":"frontend","health_path":"/","after":["api"]}]}]}`. Use actual repository folders, or an empty repository name for a standalone project. Dependencies must be in the same profile and acyclic. Health checks require a 2xx response on the service's loopback port and do not follow redirects.
- `POST /v1/projects/{project}/run-preview` starts a saved profile asynchronously with `{"profile":"Local stack"}` and returns 202. A concurrent run returns 409. Every service reports `waiting`, `starting`, `ready`, `failed`, or `blocked`. Independent branches keep running if a service fails. Existing repository preview start, stop, logs and access routes are also available.

### Shared project preview tabs

- An agent's final line `PREVIEW_HANDOFF: frontend /checkout` (or repository `root` for a standalone project) prepares a Bridge-owned tab on the repository's running preview and emits `preview.handoff` in the same task. Paths are local, with no query, fragment or external origin.
- `POST /v1/tasks/{id}/preview-handoff/{take,input,return,dismiss}` requires the current `request_seq`. Taking control binds input to the operator account (or the existing device-auth trust boundary). Input takes `event` with `kind` of `frame`, `tap`, `scroll`, `text`, or `key`. Coordinates are normalized to 0–1. Results carry a JPEG frame. Text and frames are ephemeral.
- Closing or losing the connection leaves the conversation paused. Return resumes that conversation explicitly. Dismiss allows a new instruction without resuming automatically. Tabs expire after 30 minutes or on Bridge restart; the interaction can still be dismissed. A repeated handoff to the same repository and path in the resumed task reuses the same tab while it is live.

Agents use the local `bridge/preview_agent.py` client to open and interact with a tab before handoff or after return. Bridge grants access to the current task over a local Unix socket. Opening or driving a tab requires a running preview for that task’s repository. It rejects agent input during a pending handoff. The viewer uses the regular authenticated Bridge API and never receives a Chromium debugging endpoint. Install Node.js, Playwright 1.48+ and its Chromium browser on the Bridge host. Preview apps should route sibling API calls through the frontend's dev proxy so the shared browser can stay on the selected repository origin.

Dev Ops exposes the effective WSL-side tools. `GET /v1/server/ops` keeps the existing `clis` booleans and adds `cli_details` (available, path and version), `java_path`, `android_toolchain_ready`, `adb_path` and `adb_version`. Agent availability and Dev Ops use the adapter's actual executable. Agy installation uses Google's Linux installer when a working binary is absent; installation does not imply sign-in.

For Wireless debugging, `GET /v1/server/ops/adb` also reports detected mDNS connection endpoints when available. `POST /v1/server/ops/adb/pair` accepts `{"target":"192.168.1.25:37123","code":"123456"}` using an IPv4 private LAN address and the port shown in Android's pairing dialog. The code is sent to ADB on stdin and never returned or stored. Use the separate connection endpoint and port shown on the main Wireless debugging screen with the existing `POST /v1/server/ops/adb/connect` route.

### Open a project preview from chat

An agent can end its reply with `PREVIEW_LINK: frontend /templates/example` (or `root` for a standalone project). The Bridge validates the repository against the task's project and emits a `preview.link` event. It contains a repository and a plain path. The event leaves the conversation active and does not transfer browser control.

`GET /v1/tasks/{id}/preview-link?seq={event_sequence}` checks the requested page before issuing an authenticated entry URL. A failed HTTP response is reported to the client. Account mode issues a fresh one-time entry URL on the configured preview origin. Device mode returns a Bridge-relative URL. Clients resolve it at click time. The local `preview_agent.py start REPO` command starts a Bridge-managed dev server for the agent's checkout during a build turn.

Cards emitted while a standalone task uses an isolated worktree carry `worktree: true`. Their Preview runs in the task's worktree on its own port. Opening one of these cards starts its dev server if needed and returns `worktree: true` with the entry URL. The Bridge keeps the worktree for reopening and stops its Preview when the worktree is removed. A card for a removed worktree returns HTTP 410. The normal Preview controls still manage the repository checkout.

Open in Run & Preview selects the repository from the card and opens its path in the workspace Preview tab. Android uses WebView navigation for Back and Reload. In a browser, Bridge-proxied HTML loaded in the Preview iframe receives controls for Reload and, where the frame supports the Navigation API, Back. The parent and frame accept navigation messages only from each other's expected window and origin. Back to chat returns to the current conversation.

The chat viewer offers Full, Tablet and Mobile widths. It remembers the latest plain path and scroll position for the card during the workspace session. The preview-link endpoint accepts a `path` query override for resume, scoped to the original card's repository. Queries, fragments, traversal, and dot-prefixed segments are excluded from the saved location.

The proxy returns project redirects to the browser under that repository's Preview URL so relative assets resolve from the destination page. Redirects to other origins are rejected. Preview API calls can forward request bodies up to 4 MiB.

Optional Reload after Build reloads the current page when the same conversation finishes a Build and leaves forms with edits alone. Report issue adds the plain page path, a structural element selector and an error count to the chat draft. It leaves sending the draft to the operator. Android can attach an opt-in screenshot of the visible WebView. The browser uses the existing composer attachment picker for screenshots.

Chat submissions may include `preview_repository` with the current repository folder in `POST /v1/tasks`. The Bridge keeps that selection with queued turns. A preview-only request such as “พรีวิวเว็บให้ดู”, “เปิดหน้าเว็บพรีวิวให้ดู”, “open the preview”, or `/preview frontend /templates/example` uses the Bridge-managed preview directly and emits a `preview.link` card after checking the page. The shortcut accepts only repositories in the task project. Plan turns can link an existing preview and require Build mode to start a stopped server. Requests that also ask for code changes remain normal agent turns.

## Design skills

`GET /v1/skills?project={name}` lists the shared design skills for every project. The five commands are `/brainstorming`, `/taste-skill`, `/icons`, `/impeccable`, and `/layout-audit`. `/design-workflow` loads all five for the current turn. These entries return `manual_only: true` and `enabled: false`. Invoke them in chat. Attempts to persistently enable them with `POST /v1/skills/toggle` return HTTP 400.

`/goal <outcome and acceptance checks>` is also available in every project's chat. In Build mode it guides the agent to implement, test, diagnose, and retry within the active turn until the checks pass or a blocker remains. In Plan mode it defines the checks without editing. It follows the existing Bridge time limit and approval flow. Include `/goal` again in a later turn to resume the loop explicitly.

## Bridge scratch maintenance

`POST /v1/server/ops/clean-temp` returns `supported`, `removed` and `failed`. It removes only unlocked Bridge scratch directories older than 24 hours in the Bridge data directory. The Bridge applies the same cleanup at startup. Active jobs, workspace files, saved attachments and system temporary directories are outside its scope.

Automatic repair for a single-repository Build normally runs one retry after a verification failure. A Build invoked with `/goal` runs the detected verifier even if the checkout is unchanged, allows up to two repairs and reruns the verifier after each. It stops early if the same failure returns without repository changes. Each repair receives the original goal and the latest verifier output. Grouped repositories retain their existing per-repository verification. The Bridge records a successful Hermes repair only after the verifier passes. Automatic repair leaves the Git index alone. User-initiated Git checkpoints remain available.
