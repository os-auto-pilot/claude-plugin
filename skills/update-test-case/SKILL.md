---
name: update-test-case
description: >-
  REQUIRED before calling update_one_or_more_test_cases or update_one_or_more_utils.
  Update existing Oniesoft test cases, utils and elements in two situations:
  (A) after a failed run or single test case execution, when the analysis says the test
  (not the product) is wrong; (B) when a requirement, user story, or API spec changes and
  existing test cases must follow it. Finds impacted cases, drafts step / test data / util
  / element changes, shows a diff, gets confirmation, pushes the updates, and offers a
  re-run. Use when the user asks to update/fix/edit a test case or util, or says a
  requirement/spec/story changed for a feature that already has test cases.
---

# Update Test Case / Util

Keep existing test cases and utils correct — either after a failure analysis (Mode A) or
after a requirement change (Mode B). Both modes share Steps 4–9.

> **Nothing is saved without an explicit "yes"** to the diff in Step 5.

> **Step grammar:** do not call `get_autopilot_steps` here (it is reserved for
> `/analyze-requirements`). Copy step patterns from the existing test cases and utils you
> loaded. If a change needs a step type none of them use, author that scenario through
> `/analyze-requirements` instead (Mode B, "new scenario").
>
> **Random data:** never add or keep `execute javascript` steps to generate random/dynamic data — replace them with the built-in `create a random name/email`, `create data using regex`, `create current date`, or `create a date … days ago` steps (mobile has no JavaScript steps).

---

## Step 1 — Context and mode

Read `config.json` (project root) for `projectId`, `companyId`, `userId`.

Pick the mode:
- **Mode A — failure fix:** the trigger is a failed run / test case execution.
- **Mode B — requirement change:** the trigger is a changed requirement doc, user story,
  acceptance criteria, Swagger/OpenAPI spec, or UI change — nothing has necessarily failed.

If unclear, ask: *"Is this fixing a failed test, or following a requirement change?"*

---

## Mode A — Failure fix

### A1 — Analysis

Collect from the conversation (or ask): which test cases/utils, and the analysis
(failed step, error/trace, classification). If there's no analysis yet, run one first —
`run-tests` for a single test case, or delegate to `auto-pilot:failure-analyst` for a run.

> **Never edit a test to hide a real product bug.** If the analysis says the app is
> wrong (frontend/backend defect), the test is right — hand off to defect creation.

### A2 — Load the current state

- **Test case:** `get_test_cases_with_filters` (`nameOrUniqueKey`) → the UUID, then
  `get_test_case_details` (batch all IDs in one call) → current steps, parsed test data,
  severity/testMethod/description, and the element/util IDs the steps reference.
- **Util** (any `execute util "<uuid>"` step involved in the failure):
  `fetch_util_details` with `query` = util unique key or name → `utilTestCaseSteps`,
  `testData`, `elementIds`, `uniqueKey`.
- **Elements** referenced in failed steps: `fetch_element_details_by_id`.
- **Recent history** of each test case / util / element you expect to change:
  `get_history_of_given_item_by_uuid(id=...)`. Look at the last few entries (who, when,
  what changed). If the failure analysis already includes a history finding, reuse it.

Show the user the failing step(s) in context — names, not raw UUIDs, where available.

**Use the history before drafting a fix:**
- **A recent edit caused the failure** (changed on or near the failing step, shortly
  before it started failing) → the fix may simply be reverting that edit. Show the
  user what it was and who made it, and ask: revert, or fix forward?
- **Someone else changed it in the last ~7 days** → their edit may have been a deliberate
  fix. Make sure your draft doesn't undo it, and flag it in the diff.
- **No recent changes** → nothing extra to say.

### A3 — Classify the fix

| Cause from the analysis | Action |
|---|---|
| Locator changed (element not found, selector mismatch) | `update_element` — **don't** touch the steps. Elements are shared: run `get_util_or_element_dependencies(kind="element")` and list the affected test cases. |
| Broken flow inside a util (login, create X…) | `update_one_or_more_utils` |
| A step needs an element that doesn't exist | `create_one_or_more_elements`, then reference `el:<new-id>` in the test case update |
| Wrong step order, missing wait/step, wrong assertion or expected value | `update_one_or_more_test_cases` (`testSteps`) |
| Wrong/expired test data in the test case (incl. util overrides) | `update_one_or_more_test_cases` (`setTestData` / `removeTestDataFields`) |
| Wrong default test data in a util | `update_one_or_more_utils` (`setTestData`) |
| Setup/teardown repeated across cases | Reuse an existing util (`fetch_util_details`) or `save_claude_utils`, then reference it by UUID |
| Real product defect (frontend/backend) | **No edit.** Offer defect creation → `auto-pilot:defect-creator` |
| Infrastructure / environment | **No edit.** Suggest a re-run. |

If the cause is unclear, say so and ask — don't guess an edit. Continue at **Step 4**.

---

## Mode B — Requirement change

### B1 — Understand the change

Get the change from the user: old vs new requirement/spec, a changelog, or just the new
version plus "what changed". Ask for the **module/feature** it belongs to if not obvious.

Produce a **change list** — one line per atomic change, each tagged:

| Tag | Examples |
|---|---|
| `CHANGED` | max length 50 → 100; error text changed; button renamed; status code 200 → 201; field now optional; extra confirmation step in a flow |
| `ADDED` | new field, new validation rule, new endpoint, new screen/step, new role |
| `REMOVED` | field/rule/endpoint/flow dropped |

Show the change list and ask the user to confirm it before searching. A wrong change list
means wrong edits everywhere downstream.

### B2 — Find impacted test cases, utils and elements

1. **Candidates:** `get_test_cases_with_filters` with `moduleName` / `featureName`
   (and `testMode`). Widen to the module if the feature has few cases; ask before scanning
   more than ~50 cases.
2. **Read them:** `get_test_case_details` in batches of ~20 IDs. (Don't fetch history
   for every candidate — only for the items you end up changing; see Step 4.)
3. **Utils:** collect every `utilIds` entry from the candidates → `fetch_util_details`
   (query by name/unique key) to read their steps and default test data.
4. **Match each change to cases**, using the steps, test data, names and descriptions:
   - a changed value/message/limit → cases whose assertions or test data use it
   - a changed field/screen/endpoint → cases with steps on it
   - a changed shared flow → the util that implements it
     (`get_util_or_element_dependencies(kind="util")` gives every caller)
   - a changed UI element → `get_util_or_element_dependencies(kind="element")` gives
     every test case using it, even outside the feature
5. Cases that reference none of the changes are **unaffected** — don't touch them.

### B3 — Decide the action per change

| Change | Action |
|---|---|
| `CHANGED` value / message / limit / expected result | Update the affected test cases' steps and/or test data |
| `CHANGED` flow inside a shared util | `update_one_or_more_utils` — list all callers (Step 4) |
| `CHANGED` locator only (same element, new DOM) | `update_element` |
| `CHANGED` / `ADDED` step needing a **new** element | Find the locator (below), `create_one_or_more_elements`, then update steps |
| `ADDED` scenario (new rule, field, endpoint, role) | **New test case** — don't cram it into an existing case. Hand the `ADDED` items to `/analyze-requirements` (scoped to just them) → `element-discoverer` → `/push-to-autopilot`. |
| `REMOVED` behaviour that a whole case tests | **Obsolete** — list it for the user to deactivate/delete in the platform (no tool for this). |
| `REMOVED` behaviour that only part of a case uses | Update the case: drop those steps / test data fields |
| Expected value in a negative test now valid (e.g. limit raised) | Change the test data so it is still invalid under the new rule — or mark obsolete if the rule is gone |

**Locators for new elements:**
- Web — delegate to `auto-pilot:element-discoverer` with a small working markdown
  (`requirement-change-<feature>.md` in the cwd) holding the drafted steps and an
  Element Info table for only the new elements; use the selectors it fills in.
- Mobile — Appium/Selenium xpath from a recording or codebase only; if neither exists,
  the selector value is the literal string `selector`. Never Playwright.

Continue at **Step 4**.

---

## Step 4 — Draft the change

Rules for steps (same grammar as `/analyze-requirements`):
- `testSteps` / `utilTestCaseSteps` is the **complete new list** — not a patch.
- Elements are referenced as `"el:<uuid>"`, utils as `execute util "<uuid>"` — UUIDs only.
- **A util can never call another util.** No `execute util` inside util steps (the tool
  rejects it); inline the steps instead.
- Test data placeholders: `"<field_name>"` in steps, with a value in test data.
- Util overrides in a test case: `<field>_i<N>_<util-uuid>` (N = 1st, 2nd… call of that util).
- Never pass `elements`, `utils`, `added*`/`removed*` IDs — the tool computes them.
- `description` ≤ 300 chars; `testMethod` uses the backend spelling (e.g. `Functional -Ve`).
- Mode B: if the requirement change alters what a case verifies, update its
  `testCaseName` (≤ 80 chars) and `description` too, so they still describe it.

**Recent edits (Mode B, and Mode A if not done in A2):** for each item you're about to
change, call `get_history_of_given_item_by_uuid` and check the last few entries. If
someone changed it in the last ~7 days, make sure the draft keeps their change (unless
the requirement change supersedes it) and flag it in the diff.

**Util impact:** before proposing any util change, call
`get_util_or_element_dependencies(kind="util", ids=[...])` and list every test case
that uses it. Renaming or removing a util test data field breaks callers' overrides
(`<field>_iN_<uuid>`) — call that out explicitly.

## Step 5 — Show the diff and confirm

Mode B starts with an impact summary:

```
## Impact of: "Story title max length 50 → 100"
| Change | Updated | New | Obsolete | Utils | Elements |
|---|---|---|---|---|---|
| Title max length 50 → 100 | TC-210, TC-214 | 1 (boundary 100) | — | — | — |
| Delete confirmation dialog added | TC-220 (+ 9 via Util-03890) | — | — | Util-03890 | +1 new |
| "Archive" removed | TC-230 (steps 6–8 dropped) | — | TC-231 | — | — |
Unaffected in feature: 18 test cases
```

Then, for each item (both modes):

```
### TC-1234 — <name>
Steps:
  - 7. click on "el:delete_button"
  + 7. wait for 2 seconds
  + 8. click on "el:delete_button"
Test data:
  ~ no_match_title: "abc" → "zz-no-match-zz"
Elements: + el:delete_confirm (new)    Utils: − Util-03890
Affects: 14 test cases (util change)   ← only for util/element changes
Last changed: Priya, 8 Dec — step 7 assertion edited   ← only when a recent edit matters
```

Ask: **"Apply these changes?"** — Yes / Edit / No (or pick items). Only "Yes" proceeds.

## Step 6 — Resolve `userName`

`get_user_details_by_id_or_email_or_unique_key` with `identifier` = `userId`,
`companyId` from config → use **`empName`**. Never an email or UUID.

## Step 7 — Apply, in dependency order

Batch everything of one kind into a single call — each tool runs at most 5 requests in
parallel and reports per item; one failure doesn't stop the rest.

1. `create_one_or_more_elements` — capture the new IDs; substitute them into the drafted steps.
2. `update_element` for locator fixes.
3. `update_one_or_more_utils`.
4. `update_one_or_more_test_cases`.
5. Mode B only — new scenarios: run `/analyze-requirements` → `element-discoverer` →
   `/push-to-autopilot` for the `ADDED` items (after the util updates, so new cases can
   call the updated utils).

Stop before steps 3/4 if an element they depend on failed to create.

## Step 8 — Report

| Item | Status | Changes | Notes |
|---|---|---|---|

Status meanings:
- `updated` — saved and verified by read-back.
- `unchanged` — nothing differed from the stored version; nothing sent.
- `unverified` — backend returned 200 but the read-back differs. Show the warning; do
  **not** claim success. Suggest checking the case in the platform.
- `failed` — show `error` verbatim (e.g. a new `el:`/util reference that doesn't exist).

Surface every `warnings` entry (missing test data for a placeholder, dropped util overrides).

Mode B also lists: new test cases created (unique keys), **obsolete cases for the user to
deactivate/delete**, and unaffected-case count. Update `test-coverage.md` in the cwd if it
exists.

## Step 9 — Offer a re-run

> Re-run the updated test case(s) to confirm?

Yes → `run-tests` skill, one test case at a time (the backend runs one at a time).

Mode B: ask first whether the requirement change is **already deployed** to the target
environment. If not, a failing re-run is expected — the test now describes behaviour the
app doesn't have yet. Don't "fix" the test back; re-run after the release.
