# Known Issues — auto-pilot plugin

Issues found while designing ai-backend's `/api/v2/test-cases/create`. Nothing here
has been fixed yet. Add new entries at the bottom; when one is fixed, move it to
**Resolved** with the commit hash.

| # | Area | Status |
|---|------|--------|
| 1 | `fetch_util_details` drops util steps | Resolved |
| 2 | `create-tests` skill / `test-author` agent call tools that don't exist | Open |
| 3 | `CLAUDE.md` "Pending Backend Work" is out of date | Open |
| 4 | `docs/backend-utils-create-from-claude.md` names the wrong save endpoint | Open |

---

## 1. `fetch_util_details` drops util steps

- **Where:** `server/request_response_model.py` — `class UtilOutput`; used by
  `fetch_util_details` in `server/tools.py` (`UtilOutput(**item)`).
- **Problem:** autopilot_be's `GET /utils/v1/get-all-utils/{projectId}` returns
  `utilTestCaseSteps` for each util, but `UtilOutput` doesn't declare that field, so
  Pydantic silently discards it. (`elementIds` *is* declared and comes through.)
- **Impact:** Claude can only judge whether an existing util is reusable by its
  **name** — it never sees what the util actually does. This leads to missed reuse or
  wrong reuse during `/analyze-requirements` Step 2b.
- **Fix:** add `utilTestCaseSteps: Optional[str] = None` to `UtilOutput` (the value
  is one string with `\r\n` line separators). Optionally also parse `testData`
  (a JSON string: `[{"data": {"<field>": {"value": ..., "type": ...}}}]`) so the
  override field names (`<field>_i<N>_<uuid>`) are visible.

## 2. `create-tests` skill and `test-author` agent call tools that don't exist

- **Where:** `skills/create-tests/SKILL.md`, `agents/test-author.md`,
  `skills/mobile-testing/SKILL.md` (line ~24), `skills/push-to-autopilot/SKILL.md`
  (description and line ~281).
- **Problem:** they tell Claude to call `create_test_cases` and
  `analyze_test_steps`. `create_test_cases` is commented out in `server/tools.py`
  (around line 55), and `analyze_test_steps` is not defined at all.
- **Impact:** any run that follows these instructions fails with an unknown-tool
  error, or Claude improvises a different path.
- **Fix:** either restore the tools, or rewrite these skills/agents to use the
  Claude-authored path (`/analyze-requirements` → `save_claude_utils` →
  `save_claude_test_cases`), and remove the `create_test_cases` mentions from
  `push-to-autopilot`.

## 3. `CLAUDE.md` "Pending Backend Work" is out of date

- **Where:** `CLAUDE.md` → section "Pending Backend Work".
- **Problem:** it says `POST /api/utils/create-from-claude` still has to be
  implemented and that `save_claude_utils` returns 404/500. ai-backend already
  implements it (`app/api/endpoints.py`, `create_utils_from_claude`, backed by
  `ClaudeUtilService`).
- **Impact:** Claude may tell users util saving is unsupported, or avoid calling
  `save_claude_utils`.
- **Fix:** remove the section (or mark it resolved, like the `file_ids` entry
  below it).

## 4. `docs/backend-utils-create-from-claude.md` names the wrong save endpoint

- **Where:** `docs/backend-utils-create-from-claude.md` (lines ~85–95 and the
  checklist near the end).
- **Problem:** the spec says to call `POST /utils/v1/create-util/{projectId}`; the
  implemented `ClaudeUtilService` calls `POST /utils/v1/save`.
- **Impact:** misleading for anyone maintaining the endpoint.
- **Fix:** update the spec to match the implementation, or mark the doc as
  historical.

---

## Resolved

- **#1 `fetch_util_details` drops util steps** — `UtilOutput.utilTestCaseSteps` added
  on branch `feature/update-test-cases-and-utils` (needed by the `update-test-case` skill).
