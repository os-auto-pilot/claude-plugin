---
name: analyze-run
description: Analyze a finished Oniesoft test run for top failure reasons, compare runs, or explain a stack trace in plain language. Offers to create grouped defects for unique failures after analysis. Use when the user asks why tests failed, what changed between runs, or to interpret a trace.
---

# Analyze Oniesoft test runs

> **Delegation rule:** Always delegate this task to the `auto-pilot:failure-analyst`
> subagent using the Agent tool. Pass the run ID and any comparison/trace context as the prompt.
> Do not fetch MCP data inline in the main conversation.

Fetch raw results directly from the backend and analyze them yourself — no agentic AI
endpoint is involved.

## Single run — why did it fail?

1. Call `fetch_test_run_results(test_run_id)` to get overall stats (total/pass/fail/skip
   broken down by feature, module, severity, test mode, author) and a `failed_cases` list.
2. Call `fetch_test_run_failure_details(failed_case_ids=[...])` with all IDs from
   `failed_cases` to retrieve trace stacks, test data, and test steps.
3. If a trace references an element ID → call `fetch_element_details_by_id(element_ids=[...])` for
   the element name and selector context.
4. If a trace references a util ID → call `fetch_util_details(util_id)` for the step
   definition.
5. Analyze and group failures by root cause:
   - **Real defect** — assertion mismatch, unexpected API response, business logic error
   - **Env / setup** — auth failure, missing test data, timeout
   - **Locator** — element not found (Oniesoft's semantic locators self-heal UI churn;
     persistent locator failures likely indicate a genuine UI change)
6. **Recent-change check** — did someone edit the test before it broke? Call
   `get_history_of_given_item_by_uuid(id=...)` for:
   - the failed test case (its UUID from `failed_cases`), and
   - the util and element(s) involved in the failing step (UUIDs from the trace /
     `execute util "<uuid>"` / `el:<uuid>` in the steps).

   Keep it cheap: one representative case per root-cause group plus the shared
   utils/elements of that group — about 10 calls at most; say so if you stopped early.
   Only changes that matter count: those made **after the last passing run** of that case
   (when you're comparing runs), otherwise in the **7 days before this run started**.
   Each entry has `updatedBy`, `updatedAt`, and `changes` (a text summary such as
   `testMethod: 'Functional +Ve' -> 'FUNCTIONAL_NEGATIVE'`; long test-data changes are
   truncated). Many items have no history at all — an empty list means "never edited
   since creation", not an error.

   Use the result to sharpen the classification:

   | Finding | Likely cause | Route to |
   |---|---|---|
   | Test case / util edited shortly before the failure, on or near the failing step | **Test-side regression** — the edit broke it | Test case / util fix (name the edit: who, when, what) |
   | Element's selector edited recently + element not found | **Locator edited** — check the edit, not the app | Element fix |
   | No relevant edits + assertion / API mismatch | **Product regression** — the test didn't change, the app did | Defect |
   | No relevant edits + element not found | Probably a genuine UI change | Element fix, or defect if the UI change is unintended |
   | History unavailable (error / empty) | Unknown — classify from the trace alone | Say history wasn't available |

   History is evidence, not proof — an edit near the failure makes test-side likely, but
   still check it against the trace.

## Comparing runs

- Repeat steps 1–2 for each run ID.
- Produce a side-by-side stats table (total/pass/fail by feature, module, severity).
- Highlight what improved or regressed and any shared vs. run-specific failure patterns.
- For each **regression** (passed in the earlier run, failed in the later one), run the
  recent-change check (step 6) limited to changes made between the two runs — that window
  is the most reliable signal of whether the test or the app changed.

## Explaining a stack trace

If the user pastes a raw trace, analyze it directly — no tool call needed. Identify the
root cause and a concrete likely fix.

## Reporting

- Summarize top failure reasons with concrete next steps (re-run, fix selector, adjust
  expected value, confirm a real UI change, etc.).
- Use names not raw UUIDs in the final output where available.
- Where the recent-change check found a relevant edit, say so in the failure reason:
  *"TC-210 was edited by Priya on 8 Dec (step 7 assertion changed) — likely test-side."*
- Surface any non-2xx HTTP errors verbatim.

## After analysis — offer defect creation

When the run has failures, ask after the report:

> Do you want to create defects for the failed cases?

- **No** → stop.
- **Yes** → delegate to the `auto-pilot:defect-creator` subagent (do not call `create_defect` inline).
  Pass the run ID, failure analysis, and `failed_cases`. The subagent follows
  `manage-defect-or-task` — one defect per unique failure reason with comma-separated unique keys
  in `dependency`.


## After analysis — offer test case / util fixes

If any failures were classified as **test case problems** (wrong step order, missing wait,
wrong assertion/expected value, stale test data, a broken util flow, or a changed locator),
ask:

> Some failures look like test case issues rather than product bugs. Do you want me to update those test cases?

- **No** → stop.
- **Yes** → follow `skills/update-test-case/SKILL.md` end-to-end. Pass the affected unique
  keys and, per case, the failed step, error, and proposed fix. Never call
  `update_one_or_more_test_cases` / `update_one_or_more_utils` without that skill's diff +
  confirmation step. Failures classified as real defects still go to defect creation.
