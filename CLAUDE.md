# Oniesoft Auto-Pilot Claude Plugin

> **For people working on this repo only.** Claude Code does not load a plugin's `CLAUDE.md`
> for its users. A rule users need must also be in `SERVER_INSTRUCTIONS` (`server/tools.py`,
> rules for every conversation) or in the relevant skill or agent.

## Project Overview

This is a Claude Code plugin (MCP server) that integrates Claude with the Oniesoft test automation platform. It lets Claude author, push, run, and analyze test cases via MCP tools. The plugin has three layers:

- **`server/`** — FastMCP server exposing ~40 typed REST wrapper tools
- **`skills/`** — Skill playbooks (SKILL.md files) that guide Claude through multi-step workflows
- **`agents/`** — Specialist subagents delegated to for heavy lifting (failure analysis, element discovery, etc.)

## Project Connection Details

Company ID, user ID, project ID, and the three API URLs are per-project settings, stored in a `config.json` file in the project folder (the directory you're working in — read it directly, the same way you read any other file in the repo).

**At the start of each session, read `config.json` from the project root and keep `companyId`/`projectId`/`userId` in mind for the rest of the conversation.** Pass them explicitly as `projectId` / `companyId` / `userId` (or `registerId` where a tool asks for the user's ID) on every tool call that accepts them — do not assume they are auto-injected. (`server/launch.py` also tries to inject them as environment variables at server startup as a bonus fallback, but this depends on the MCP host launching the server with the project directory as its working directory, which is not reliable — don't depend on it.)

The **API key** is set in the workspace **`.env`** file (`PLATFORM_API_KEY=...`) or
the OS environment. Generate one in the platform under Users → API Keys. It is
injected automatically — never read or pass it in chat. Claude Desktop does not
collect plugin `userConfig` values today, so `.env` is the supported path for
desktop installs. CLI installs may still fall back to `~/.claude/.credentials.json`
if the key was provided via `claude plugin install --config platform_api_key=...`.

If `config.json` is missing a value you need, or a tool call fails with "No project_id given and no default configured" (or similar for company/user ID), ask the user for the missing value directly — never search `.credentials.json`, `settings.json`, or other config files to hunt for identifiers like emails or registerIds. Those files hold secrets and are out of scope for resolving a missing project/company/user ID.

**Project `config.json` format**:
```json
{
  "companyId": "43e4f7c3-1a17-4627-8d95-49fd59076851",
  "projectId": "248af507-c75c-4590-95b8-4145891df8d0",
  "userId": "15eb541f-2dbe-403f-8191-9e1ad15fc0ef",
  "platformApiUrl": "http://localhost:8000",
  "backendUrl": "http://localhost:8088"
}
```

## Author / created_by Fields

`save_claude_utils` (`userName`) and `save_claude_test_cases` (`created_by`)
require a **plain human display name**, e.g. `"Surya"` — never an email
address, never a UUID. Resolve it via `get_user_details_by_id_or_email_or_unique_key`
and use **`empName`** from the response. Passing an email (contains `@`) or a
UUID does not raise a validation error — the backend silently drops the entire
batch and returns a generic `{"detail": "No test cases were saved"}` with no
indication of which field caused it. Full detail and other related backend
quirks (bare-tag CSS selectors, a ~300-char `description` limit) are documented
in `skills/push-to-autopilot/SKILL.md` under "Known backend quirks".

`get_user_details_by_id_or_email_or_unique_key` requires a real `companyId` —
read it from `config.json` per the Project Connection Details section above.
Never pass a placeholder/zero-filled UUID for `companyId` (or any other
required ID) just to make a call succeed structurally — a wrong ID produces a
misleading "not found" error instead of the real problem (a missing config
value). Ask the user for it if it's genuinely unavailable.

## Tool Scope Rules

`get_autopilot_steps` — **only call this tool from within the `/analyze-requirements` skill**, during Step 2c before writing any autopilot steps. Never call it in any other skill, agent, or inline conversation.

`update_one_or_more_test_cases` / `update_one_or_more_utils` — **only call after following
`skills/update-test-case/SKILL.md` through its diff + confirmation step.** Never edit a test
case to hide a real product defect, and never change a util without first listing its
dependents (`get_util_or_element_dependencies`) — a util change affects every test case
that calls it.

`create_defect` / `update_defect` / `create_task` / `update_task` / `create_todo` /
`update_todo` — **only call after
reading and following `skills/manage-defect-or-task/SKILL.md` through its confirmation
step**, or from within the `defect-creator` subagent which enforces that flow. The assignee
always comes from `get_users_assigned_to_project` (`empName` → `assignedTo`, `userId` →
`assignedToUUID`) — never ask the user for a UUID. `add_comment_to_defect` /
`add_comment_to_task` / `add_comment_to_todo` follow the same skill's comment flow (find
item, confirm). Whenever an existing defect, task, or todo is discussed, updated, or
commented on, also read its comments (`get_comments_for_defect` / `_task` / `_todo`) —
they often hold the real latest state.

## No Direct API Calls

Use only the MCP tools this plugin exposes. Never call the Oniesoft backend or Platform API
directly (curl, Bash, Python, fetch) and never read `.env`/credentials to do so — in the main
conversation or any subagent. If no tool exists for a request (e.g. creating or updating
epics, stories, or sprints), say it isn't supported yet and point the user to the Oniesoft
web app.

## Agent Delegation Rules

When the user asks to analyze an Oniesoft test run (why it failed, compare runs, interpret a stack trace), always delegate to the `auto-pilot:failure-analyst` subagent via the Agent tool instead of calling MCP tools inline in the main conversation.

When the user asks about, or asks to create, update, reassign, or comment on, a defect, task, or todo (log a
bug, file an issue, create a task, change a status…) — or confirms defect creation after a
test-run analysis — always delegate to the `auto-pilot:defect-creator` subagent instead of
calling the defect/task/todo tools inline in the main conversation.

## Three-Phase Test Case Workflow

The core workflow for generating test cases is:

| Phase | Skill | What happens |
|---|---|---|
| 1 | `/analyze-requirements` | Analyze requirement docs / Swagger / codebase → generate markdown test cases + utils |
| 2 | `element-discoverer` agent | Enrich markdown with locators: web = Playwright/CSS/XPath (Playwright MCP allowed); mobile = Appium/Selenium xpath only. Mobile with no recording/codebase → selector value `selector`; never Playwright MCP or locator JSON |
| 3 | `/push-to-autopilot` | Read enriched markdown → call `save_claude_utils` then `save_claude_test_cases` |

**Keeping existing test cases current** — `/update-test-case` has two modes: **A** fixes
tests after a failure analysis (test-side problems only, never to hide a product bug);
**B** follows a requirement/spec change — finds impacted test cases, utils and elements,
updates them, sends genuinely new scenarios back through Phases 1–3, and lists obsolete
cases for the user (no deactivate/delete tool). `/analyze-requirements` Step 2a routes to
Mode B when the feature already has test cases.

## Performance Test Case Workflow

A separate, standalone workflow — not part of the three-phase pipeline above (no `el:` elements,
no Phase 2 discovery):

| Step | Skill/Tool | What happens |
|---|---|---|
| 1 (only if CSV-driven) | `/create-datafile` | Generate + validate a CSV, upload via `upload_datafile` → returns a file `id` |
| 2 | `/performance-testing` | Author load-test steps from a Swagger doc (single endpoint, or multi-endpoint flow with correlation) |
| 3 | `save_claude_test_cases` | Push with `test_mode="Performance"`, `file_ids` set when a CSV was created |

Claude authors all performance-test content itself — this workflow never calls the platform's
separate AI-driven performance-test-generation endpoint. `/create-datafile` is also usable
standalone, independent of performance test cases.

## Utils (Reusable Test Components)

Utils are reusable test flows (login, logout, create user, etc.) that can be called from multiple test cases. Key rules:

- A util is identified when a setup/teardown flow appears in 2+ test cases
- Utils are always referenced in test case steps by **UUID**, never by name: `execute util "3fa85f64-..."`
- Utils are created via the `save_claude_utils` MCP tool **before** `save_claude_test_cases`
- **A util can never call another util.** `execute util "<uuid>"` is only valid inside a test case's own steps — never inside a UTIL-NNN section's own Autopilot Steps. Nested/chained util calls are not supported by the autopilot backend. If a util's flow would otherwise need another util's steps, inline those steps directly in the util instead of referencing it.
- Utils have their own test data. A test case can optionally override util test data using: `<field>_i<N>_<util-uuid>` where N = invocation number (1 = first call, 2 = second call). Override is not mandatory.
- Before creating new utils, always call `fetch_util_details` to check if an existing util can be reused

### Test Data Override Example

Login util (id: `3fa85f64-5717-4562-b3fc-2c963f66afa6`) has fields `email` and `password`.
A test case calling it twice with different credentials:

```
Step 1: execute util "3fa85f64-5717-4562-b3fc-2c963f66afa6"   ← first call
Step 2: [do something]
Step 3: execute util "3fa85f64-5717-4562-b3fc-2c963f66afa6"   ← second call
```

Test data in the test case:
```
email_i1_3fa85f64-5717-4562-b3fc-2c963f66afa6    = admin@example.com
email_i2_3fa85f64-5717-4562-b3fc-2c963f66afa6    = user@example.com
password_i1_3fa85f64-5717-4562-b3fc-2c963f66afa6 = AdminPass@1
```

## Key Files

| File | Purpose |
|---|---|
| `server/tools.py` | All MCP tool definitions (~40 tools) |
| `server/request_response_model.py` | All Pydantic request/response models |
| `server/client.py` | Thin HTTP client (no business logic) |
| `server/local_mobile.py` | Finds local devices; starts/stops emulator, Appium and tunnel client. Tracks what it started in `<data>/local_mobile/started.json` so `stop` never touches the user's own processes |
| `skills/analyze-requirements/SKILL.md` | Phase 1 skill — requirement analysis + util/test case generation |
| `skills/push-to-autopilot/SKILL.md` | Phase 3 skill — push markdown to backend |
| `skills/run-tests/SKILL.md` | Run test cases or test runs (incl. Performance load profile) |
| `skills/schedule-test-run/SKILL.md` | Schedule an existing test run for a future date/time + environment |
| `skills/analyze-run/SKILL.md` | Failure analysis workflow |
| `skills/manage-defect-or-task/SKILL.md` | View / create / update / comment on defects, tasks, and todos (assignee picker, confirmation); groups run failures into defects |
| `skills/update-test-case/SKILL.md` | Update test cases / utils / elements — after a failure analysis (Mode A) or a requirement change (Mode B) |
| `server/step_diff.py` | Pure helpers: parse step refs, diff element/util IDs, merge test data |
| `agents/element-discoverer.md` | Phase 2 — web locators (Playwright/CSS/XPath) or mobile Appium/Selenium xpath; no recording/codebase on mobile → `selector` |
| `agents/failure-analyst.md` | Deep failure triage (delegated, not inline) |
| `agents/defect-creator.md` | Defect, task & todo view/create/update/comment (delegated, not inline) |
| `docs/backend-utils-create-from-claude.md` | Backend implementation spec for the util creation endpoint |
| `skills/create-datafile/SKILL.md` | Generate + upload a CSV data file (standalone) |
| `skills/performance-testing/SKILL.md` | Author performance/load test cases, zero-LLM push |
| `docs/backend-performance-test-fileids.md` | Backend implementation spec for attaching CSV files to zero-LLM test cases |

## MCP Tool Reference (most-used)

| Tool | What it does |
|---|---|
| `save_claude_utils` | Batch-create utils identified by Claude; returns UUIDs — call before `save_claude_test_cases` |
| `save_claude_test_cases` | Batch-create test cases authored by Claude; no LLM re-analysis |
| `fetch_util_details` | Search/filter existing utils by name, module, feature, testMode |
| `fetch_test_run_results` | Get all results for a completed run |
| `fetch_test_run_failure_details` | Get stack traces for failed cases |
| `get_feature_id_by_name_or_unique_key` | Resolve feature UUID — needed before pushing test cases or utils |
| `upload_datafile` | Upload a CSV data file to `datafiles/v1/upload`; returns the file `id` used in a test case's `file_ids` |
| `run_test_case` | Start one test case; carries the load profile for Performance cases, and where to run for Web and Mobile. Refuses those until the user has chosen |
| `get_mobile_apps` | Uploaded apps to choose from for a Mobile run |
| `get_run_locations` | Where a Web or Mobile case can run, this computer first. The endpoint also returns device cloud credentials; the tool must never pass them on |
| `wait_for_test_execution_completion` | Wait up to ~3.5 min per call; `In Progress` means call it again. Completion comes from the test case's own status, the verdict from its result rows |
| `get_environments_assigned_to_user` | List a user's environments — the source for any environment prompt |
| `schedule_test_run` | Set an existing test run to execute later; `environment` is a **name**, not a UUID |
| `get_users_assigned_to_project` | List users on a project — assignee picker for defect creation |
| `create_defect` | Log a defect; link failed test cases via `dependency` (comma-separated unique keys) |
| `get_defects_with_filters` | Search existing defects by name, status, priority, assignee |
| `get_tasks_with_filters` | Search existing tasks the same way (task status values) — resolves a task's UUID |
| `create_todo` / `update_todo` / `add_comment_to_todo` | Todo equivalents — no module/feature; `update_todo` changes only state, status, priority, assignee, target date |
| `get_todos_with_filters` | Search todos (task status values) — resolves a todo's UUID |
| `get_comments_for_defect` / `_task` / `_todo` | All comments on an item by UUID — read them whenever an item is discussed |
| `get_history_of_task_or_defect_or_todo` | Change history of a defect/task/todo (who changed what, when) — for "how did it get here" questions |
| `get_history_of_given_item_by_uuid` | Audit trail of any item by UUID (test case, element, util, run, module, feature) |
| `add_comment_to_defect` | Add a comment to a defect by UUID; `commentedBy` is a display name (`empName`), never an email/UUID |
| `create_task` | Create one task (no AI); needs `assignedTo` + `assignedToUUID`, `module`/`feature` UUIDs; all `*By`/`assignedTo` are display names |
| `update_task` | Update a task by UUID — merges onto current state; `assignedToUUID` always required (current assignee's if not reassigning) |
| `add_comment_to_task` | Add a comment to a task by UUID; `commentedBy` is a display name |
| `get_test_case_details` | Full current content of test cases (steps, parsed test data, referenced el/util IDs) |
| `update_one_or_more_test_cases` | `PATCH /testcases/v1/update`, ≤5 parallel; computes element/util link diffs from steps; read-back verified |
| `update_one_or_more_utils` | `PATCH /utils/v1/update`, ≤5 parallel; looks util up by unique key via `get-all-utils` |
| `create_one_or_more_elements` | Batch element creation, ≤5 parallel, per-item results |
| `get_util_or_element_dependencies` | Test cases/runs/suites depending on a util or element |

## Test Case / Util Updates

Swagger is the source of truth for field names. `UpdateTestCaseDto` uses **`elements`** and
**`utils`** for the full link lists (the web UI sends `elementIds`/`utilIds` — a frontend
bug, not to be copied); `UpdateUtilDto` uses `elementIds`. `GET /testcases/v1/get/{id}`
returns no link lists, so the "before" state is parsed from the stored steps.
Element/util fields are only sent when steps actually change. Test data is replaced
wholesale on the backend, so the tool always sends the merged complete set. Write
batches (updates, element creation) are capped at 5 concurrent requests
(`MAX_PARALLEL_WRITES` in `server/tools.py`).

## Performance Run Profile

Virtual users, ramp pattern, and duration are **run-time config**, never authored into
steps (see `skills/performance-testing/SKILL.md`). Defaults live in the backend's
`LoadProfileValidator` and are applied there when a field is omitted — **100** VUs,
**linear**, **1m**. Send only what the user explicitly chose so those defaults stay the
single source of truth.

Field names on the wire must match the backend's `TestCaseRunDto` exactly —
`virtualUsers` (plural), `duration`, `rampPattern`. A misspelled field is dropped
silently by Jackson and the run falls back to defaults with no error, so a "why did it
run with 100 users?" bug looks like a backend problem when it's a typo.

Duration from this plugin is capped at **3 minutes**; longer runs belong on
https://www.osautopilot.com. `RunTestCaseInput` enforces the cap, but `run-tests` should
catch it first so the user gets an explanation instead of a validation error.

## Pending Backend Work

`POST /api/utils/create-from-claude` needs to be implemented on the Platform API (`agentic_ai_be`). The full spec is in `docs/backend-utils-create-from-claude.md`. Until this endpoint exists, `save_claude_utils` will return a 404/500 — the rest of the plugin is complete.

~~`ClaudeTestCaseInput.file_ids` backend gap~~ — **RESOLVED (2026-08-04).** The matching `file_ids` field was added to the Platform API's zero-LLM test-case model, and forwarded into the downstream `SingleTestCase.fileIds` — see `docs/backend-performance-test-fileids.md` for the applied change and live verification. The performance-testing workflow (upload, `test_mode="Performance"`, the full DSL, `file_ids` attachment) is now confirmed working end-to-end against a real dev instance.
