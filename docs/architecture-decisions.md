# Architecture decisions (MVP)

### ADR-001 — Native Android UI, on-device local runtime
Decision: UI in Jetpack Compose (Kotlin). Run development processes in Termux on **same Android tablet**; communicate only over `127.0.0.1:8765`. No remote dev server, no browser as shell. Preview uses embedded WebView by design.

Reason: Full embedded Linux runtime under Android is difficult and must be verified on physical devices. Termux initially provides a reliable userland and its official `RUN_COMMAND` integration; a future embedded native runtime must satisfy the same API contracts.

Tradeoff: two installed apps in MVP, Kotlin and Python rather than one implementation language. A later Kotlin-native bridge or migrated native Go bridge may remove Python, but should follow verified protocols.

### ADR-002 — Event log and task lifecycle
Events are stored with increasing SQLite sequence; client polls after cursor to reconnect. Task state is stored in SQLite. Starting agent sessions and completing work are separate transitions. A task can be `NEEDS_VERIFICATION`, `INTERRUPTED`, `BLOCKED_SETUP` or `FAILED`; no false completion when build/test is unavailable.

On startup any in-flight tasks are marked interrupted. The current implementation does not reattach orphaned Codex processes; do not auto-resume them without conflict detection.

### ADR-003 — Agent integration and continuation
MVP Codex `exec --json` for actionable proof-of-concept; persist `thread.started` ID on success; `codex exec ... resume` for followups. Later replace this adapter with official Codex `app-server` (streaming JSON-RPC and approval handoff) similar to AntiGem's design. Do not port AntiGem's GPL source without license review.

### ADR-004 — Security
Loopback-only binding, bearer token, Android Keystore storage, refuse file traversal/symlinks outside workspace, 256 KiB file edit limit, no shell construction from arbitrary project names, whitelist GitHub HTTPS clone URLs and do not use bypass-sandbox flags. OpenAI CLI may still view files inside workspace, including secrets; prompt rules are not a filesystem sandbox. For production, separate secrets and add executable-level file access controls.

### ADR-005 — Controlled use of OSS research
Happier informs session contracts; Claudable preview lifecycle; CloudCLI settings; ForgeStudio agent-first workflow; AionUI process recovery; AntiGem local runtime and JSON-RPC. No direct GPL/AGPL source bundled. Full clone, graph and test audit must precede substantive porting.

### ADR-006 — Android Foreground Service and WakeLock for Background Survival
Decision: Implement `AgentForegroundService` (foregroundServiceType="dataSync") with an ongoing persistent notification and a partial CPU WakeLock while tasks are actively running.
Reason: Android battery optimizations and OEM task killers aggressively kill background processes or put CPUs into deep sleep when the screen turns off. A foreground service with ongoing status notifications and an immediate "Cancel Task" action provides user transparency and execution survival.

### ADR-007 — Interactive Tool Approvals and Safe Defaults
Decision: Introduce an `approvals` table in SQLite, REST endpoints (`/v1/tasks/{id}/approvals`), and a native Compose banner.
Reason: Autonomous agents can propose destructive actions (e.g. deleting files, shell commands, or git pushes). The bridge pauses execution, marks task as `WAITING_APPROVAL`, and enforces a 120-second timeout with a secure-by-default denial if the user does not explicitly approve.

### ADR-008 — Normalized Capability-Aware Agent Adapters
Decision: Encapsulate CLI differences into a normalized `AgentAdapter` interface. Support Codex, Claude Code, and OpenCode with explicit capability flags (`supports_resume`, `can_plan`, `can_build`, `allowed_models`). The bridge exposes `/v1/agents` indicating whether each CLI is installed on device.
Reason: Different agents use different parameters and flags. Standardizing capabilities prevents brittle assumptions and allows the UI to dynamically show available agents without breaking single-agent simplicity.

### ADR-009 — Explicit Git Review and Commit Safety
Decision: Provide read-only `/v1/projects/{name}/git/status` and `/v1/projects/{name}/git/diff` endpoints, with mutating `/v1/projects/{name}/git/commit` restricted to explicit user-triggered actions. Never allow agents to push or commit autonomously.
Reason: Users must retain complete authority over Git version control and repository history. Preventing unprompted agent commits or pushes protects against unwanted destructive repository overwrites.

### ADR-010 — Per-Project Instructions and Context Injection (AGENTS.md / CLAUDE.md)
Decision: Automatically discover and inject repository instructions from `AGENTS.md` or `CLAUDE.md` in the workspace root into the agent execution prompt, bounded to 4000 characters with regex credential redaction. Expose `/v1/projects/{name}/instructions` for direct inspection and edits.
Reason: Development standards, test conventions, and architecture contracts are frequently defined in repository root markdown files. Injecting them ensures consistent compliance without manual user retyping.

### ADR-011 — Progressive Disclosure Settings Hierarchy
Decision: Reorganize Settings into distinct tabbed/categorized cards: General & Layout, Agents & Runtime, Projects & Instructions, Security & Secrets, and Diagnostics & Health.
Reason: Prevents UI cognitive overload on tablet touchscreens while enabling rapid diagnostic inspection and credential rotation without navigating desktop-like configuration trees.

### Workspace accounts over HTTPS

OpenID Connect with Authorization Code and PKCE enables the same account on web and Android. Only configured provider subjects are trusted workspace operators. For the current single-workspace architecture an admitted account can use the existing terminal and project tools. Invitations are configured by the server operator.

The Bridge issues revocable sessions per browser or Android client. Android begins in its external browser and returns via a verified HTTPS App Link with a bound one-time grant. A separate preview hostname isolates project content from application sessions. GitHub App installation grants are scoped independently to one configured repository for each push.

For a personal workspace, device pairing can use an existing HTTPS Cloudflare Tunnel without an external identity provider. The WSL operator issues the initial one-time code. Authorized devices may then invite additional devices, and each browser or APK session can be revoked individually. A paired device is a trusted operator of the same workspace.

### Shared design skills

Bridge ships compact, original instructions adapted to OmniDev's chat and approval flow. The workflows were reviewed against [Superpowers Brainstorming](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/brainstorming/SKILL.md), [Taste Skill](https://github.com/Leonxlnx/taste-skill/blob/952435f63acece7d2fcb4b4d3c1786c1c43603e0/skills/taste-skill/SKILL.md), [Icons](https://github.com/laguagu/claude-code-nextjs-skills/blob/4abb0969a6aa20889465afb9db40fa6793c08e39/skills/icons/SKILL.md), and [Impeccable](https://github.com/pbakaus/impeccable/blob/6a5c946804d4429fbc04662917b5f1d1cd276be9/.claude/skills/impeccable/SKILL.md). The catalog uses the existing slash activation path. It preserves explicit invocation and ships without upstream executables. Layout Audit is an OmniDev skill with Web and Android verification paths.
