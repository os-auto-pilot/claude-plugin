# Oniesoft Test Platform — Claude Code plugin

Drive the Oniesoft test platform from Claude Code (or any MCP-capable AI). Claude
becomes the orchestration brain; the plugin's bundled MCP server exposes the
platform's capabilities as tools:

- **Generate** web, API, and **native mobile** test cases from plain language.
- **Run** web, API, performance and **native Android/iOS** test cases, with **self-healing
  semantic locators**. Mobile tests run on a phone connected to your computer, Sauce Labs or
  BrowserStack. Schedule test runs.
- **Analyze** failures: top reasons, run comparison, stack-trace explanations.

## What's inside

| Component | Purpose |
|---|---|
| `server/` | Bundled MCP server — a thin HTTP client over the platform (`:8000`) and execution engine (`:3232`). No business logic; the backends do the work. |
| `skills/` | Workflow playbooks: `analyze-requirements`, `push-to-autopilot`, `create-tests`, `update-test-case`, `run-tests`, `schedule-test-run`, `mobile-testing`, `performance-testing`, `create-datafile`, `analyze-run`, `manage-defect-or-task`. Claude invokes them automatically or via `/`. |
| `agents/` | Subagents: `test-author`, `element-discoverer`, `failure-analyst`, `defect-creator`. |
| `.mcp.json` | Registers the MCP server, started through `server/venv_launcher.py` (API key read from workspace `.env` at runtime). |
| `hooks/hooks.json` | SessionStart: builds the server's persistent venv under `${CLAUDE_PLUGIN_DATA}/venvs/` and registers the server with Claude Desktop. |

## Requirements

- [Claude Code CLI](https://code.claude.com/docs/en/install)
- [uv](https://docs.astral.sh/uv/getting-started/installation/) (builds the MCP server's venv and starts it)
- Python 3.10+ (auto-installed by `uv` on first run if missing)
- Running Oniesoft backends reachable from your machine:
  - platform API (`agentic_ai_be`), default `http://localhost:8000`
  - execution backend, default `http://localhost:8088`
- A personal **API key** (generate one in the platform: Users → API Keys)

## Install

**Full step-by-step guide:** [docs/Claude_Plugin_Installation_Guide.md](docs/Claude_Plugin_Installation_Guide.md)

**Quick start (inside a Claude Code session):**
```
/plugin marketplace add https://bitbucket.org/onie-soft/auto-pilot-claude-plugin.git
/plugin install auto-pilot@oniesoft
```

On enable, add a **`.env`** file in your project with `PLATFORM_API_KEY=...`.
Per-project IDs and API URLs go in `config.json` — see the
[installation guide](docs/Claude_Plugin_Installation_Guide.md#configure-your-project).

**For development (no marketplace):**
```bash
claude --plugin-dir /path/to/auto-pilot-claude-plugin
```

## Auth

The plugin sends your API key as the `x-api-key` header on every call. It is the
single credential — no JWT is held in the plugin. Keys are scoped
(`generate` / `run` / `read`); a `401` means the key is missing/expired, a `403`
means it lacks the scope for that action.

## Tools

**Test Case Authoring**
`get_autopilot_steps`, `fetch_util_details`, `save_claude_utils`, `save_claude_test_cases`,
`create_test_case_from_defect`, `upload_datafile`

**Test Case & Util Updates** (via the `update-test-case` skill)
`get_test_case_details`, `update_one_or_more_test_cases`, `update_one_or_more_utils`,
`get_util_or_element_dependencies`

**Test Execution**
`run_test_case`, `wait_for_test_execution_completion`, `get_mobile_apps`,
`get_run_locations`. Web and Mobile runs always ask where to run; this computer is recommended.

**Runs on this computer**
`check_local_setup`, `start_local_setup`, `stop_local_setup`. Web and Mobile need Node.js 20.12+;
Mobile also needs Android Studio (Android) or Xcode on a Mac (iOS). Downloads always need the
user's OK. Set `TUNNEL_SERVER_URL` in `.env` to use another tunnel server.

**Test Run Management**
`create_test_run`, `clone_test_run`, `schedule_test_run`, `get_test_runs_with_filters`,
`add_or_remove_test_cases_from_test_run`, `get_test_cases_with_filters`

**Failure Analysis**
`fetch_test_run_results`, `fetch_test_run_failure_details`, `fetch_element_details_by_id`,
`get_history_of_given_item_by_uuid`

**Defects, Tasks & Todos**
`get_defects_with_filters`, `create_defect`, `update_defect`, `add_comment_to_defect`,
`get_tasks_with_filters`, `create_task`, `update_task`, `add_comment_to_task`,
`get_comments_for_defect`, `get_comments_for_task`, `get_history_of_task_or_defect_or_todo`,
`get_todos_with_filters`, `create_todo`, `update_todo`, `add_comment_to_todo`, `get_comments_for_todo`,
`get_users_assigned_to_project`

**Projects & Modules**
`get_project_id_by_name`, `get_projects_assigned_to_user`, `create_module`,
`get_module_id_by_name_or_unique_key`, `create_feature`, `get_feature_id_by_name_or_unique_key`

**Elements**
`create_one_or_more_elements`, `update_element`, `get_element_details_by_name_or_unique_key`

**Users & Environments**
`get_user_details_by_id_or_email_or_unique_key`, `get_environments_assigned_to_user`,
`get_web_environment_details_by_name_or_unique_key`

## Develop & test

```bash
uv run --with-requirements requirements-dev.txt --python ">=3.10" -m pytest tests/ -q
claude plugin validate . --strict
```
