# Changelog

## Unreleased

- **No built-in API key.** The server used a shared default key when none was configured.
  Now every tool call fails with setup instructions until the user sets their own
  `PLATFORM_API_KEY`. **Anyone who was relying on the default must add a key.**
- **Waiting for a test case works for long, stopped and crashed runs.** Each call waits up
  to about 3.5 minutes, then returns `In Progress` instead of an error. Stopped runs are
  reported as `Aborted`, and data-driven cases wait for every row and fail if any row failed.
- **Skills and agents only name tools that exist.** `create-tests` and `test-author` now
  author steps themselves.
- **Web and Mobile runs ask where to run.** `get_run_locations` offers this computer first, as
  recommended, then the Oniesoft server (Web only) and the user's BrowserStack or Sauce Labs
  devices. `run_test_case` refuses a Web or Mobile case until the user has chosen; **Web no
  longer defaults to the server.** Device cloud credentials are never returned.
- **Mobile test cases can be run.** `get_mobile_apps` lists the apps, and `run_test_case` takes
  `apkId`.
- **Local setup for Web and Mobile.** `check_local_setup`, `start_local_setup` and
  `stop_local_setup` start Appium and the tunnel client, and for Mobile also find and start the
  Android or iOS device. Missing parts are downloaded only after the user agrees.
- **Rules now reach users.** They were only in `CLAUDE.md`, which Claude Code doesn't load
  for plugin users; they are now sent as MCP server instructions.
- **More careful mobile failure advice.** Android can close an app mid-test, so Claude offers a
  re-run before it blames the locator or suggests changing the test.

## 0.1.2

- **MCP server starts from a persistent venv** — fixes the server never starting
  on Windows with `Failed to install: pywin32-312-…whl … failed to remove
  directory …\uv\cache\builds-v0\.tmp…`. Previously every start ran
  `uv run --with-requirements`, which rebuilt a throwaway environment (including
  `pywin32`, a Windows-only `mcp` dependency) each time; parallel starts or
  antivirus scans locked uv's temp directory. The new stdlib-only
  `server/venv_launcher.py` builds one venv per requirements + Python version
  under `${CLAUDE_PLUGIN_DATA}/venvs/`, behind a cross-process file lock, retries
  a failed install, then runs `server/launch.py` with it. `.mcp.json`, the
  SessionStart hook and the Claude Desktop registration all use it, and the
  Desktop entry now passes `CLAUDE_PLUGIN_DATA` so both share one venv.
- `uv run` calls now pass `--no-project`, so a `pyproject.toml` in the user's
  workspace is never synced by the plugin.

## 0.1.1

- **API key from workspace `.env` or OS environment** — no longer depends on
  Claude's `userConfig` / plugin Configure UI (which Claude Desktop does not
  support today). `server/launch.py` reads `PLATFORM_API_KEY` from the process
  environment first, then the workspace `.env`, then `~/.claude/.credentials.json`
  as a CLI-install fallback. Removed `userConfig` from `.claude-plugin/plugin.json`
  and `${user_config.platform_api_key}` from `.mcp.json`.
- Added `.env.example`.

## 0.1.0

Initial release.

- Bundled MCP server (`server/`) with 9 tools over the platform API (`:8000`) and
  execution engine (`:3232`): `create_test_cases`, `analyze_test_steps`,
  `create_test_case_from_defect`, `run_tests`, `get_run_status`, `stop_tests`,
  `analyze_test_run`, `compare_test_runs`, `analyze_stack_trace`.
- Skills: `create-tests`, `run-tests`, `mobile-testing`, `analyze-run`.
- Subagents: `test-author`, `test-runner`, `failure-analyst`.
- Self-bootstrapping launcher (`server/launch.py`) + SessionStart hook: creates a
  venv under `${CLAUDE_PLUGIN_DATA}` and installs deps on first run / when
  requirements change.
- API-key auth via the `x-api-key` header, sourced from the sensitive
  `platform_api_key` user config.
