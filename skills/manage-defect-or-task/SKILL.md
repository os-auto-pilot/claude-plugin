---
name: manage-defect-or-task
description: >-
  REQUIRED before calling create_defect, update_defect, create_task, update_task,
  create_todo, or update_todo. View, create, update, or comment on an Oniesoft defect, task,
  or todo: picks the assignee from the
  project's user list (so the user never needs a UUID), resolves module/feature, reads the
  item's comments for context, shows a confirmation table, then writes. Also groups test-run
  failures into defects. Use when the user asks about a defect, task, or todo (status,
  history, what's happening with it), asks to log a bug, create/file a defect or issue,
  create a task or todo, update / reassign / change the status of one, or add a comment. Do NOT call those tools
  directly; follow this skill end-to-end or delegate to the defect-creator subagent.
---

# Manage Defect, Task, or Todo

One flow for **view**, **create**, **update**, and **comment** on **defects**,
**tasks**, and **todos**.

| | Defect | Task | Todo |
|---|---|---|---|
| Find | `get_defects_with_filters` | `get_tasks_with_filters` | `get_todos_with_filters` |
| Create | `create_defect` | `create_task` | `create_todo` |
| Update | `update_defect` | `update_task` | `update_todo` |
| Read comments | `get_comments_for_defect` | `get_comments_for_task` | `get_comments_for_todo` |
| Change history | `get_history_of_task_or_defect_or_todo` (`itemType="defect"`) | same, `itemType="task"` | same, `itemType="todo"` |
| Comment | `add_comment_to_defect` | `add_comment_to_task` | `add_comment_to_todo` |
| Full description | `get_defect_description_or_steps` | in the search result | in the search result |
| Module / feature | required | asked for | none |

## Tool boundary and out of scope

- Use **only** the MCP tools listed above. Never call the Oniesoft REST API directly (curl,
  Bash, Python, fetch, …) and never read `.env`/credentials/config to build a request.
- **Epics, stories, and sprints are not supported yet** — no tool exists to create, update,
  or comment on them. Reply: "Epics, stories, and sprints aren't supported by this plugin
  yet — please use the Oniesoft web app." Do not attempt a workaround.
- `sprint` / `story` on a defect or task are plain link fields; setting them does not create
  or edit the sprint or story itself.
- Any other operation with no tool (or a field the update tool doesn't accept): say it isn't
  supported yet and point to the web app.

## Ground rules

- **Never ask the user for a UUID** — not for the assignee, the item, the module, or the
  feature. Resolve all of them with the lookup tools below.
- **Name fields take display names.** `createdBy`, `assignedTo`, `assignedBy`, `updatedBy`,
  `developedBy`, `verifiedBy`, `automatedBy`, `reviewedBy`, `commentedBy` = `empName`,
  never an email or UUID. The tools reject emails/UUIDs.
- **No write without confirmation.** Every create/update/comment shows a confirmation
  table first and waits for an explicit "yes".
- **Comments are part of the item.** Whenever you look up an existing defect, task, or todo —
  to answer a question about it, update it, or comment on it — also fetch its comments.
  The fields show the recorded state; comments often hold the real latest state (repro
  notes, blockers, "fixed in build X", who's picking it up).
- **IDs from `config.json`.** Read `companyId`, `projectId`, `userId` from the project's
  `config.json` and pass them explicitly. If one is missing, ask the user for it.

---

## Step 1 — Work out what to do

From the request, determine:

1. **Item type:**
   - **Defect** — something is broken: bug, issue, failure.
   - **Task** — project work tied to a module/feature: build, test, automate, review X.
   - **Todo** — a lightweight reminder or action item with no module/feature: "remind me
     to…", "todo: …", follow-ups, chores.

   The user saying "to-do" / "todo" means a todo. If it's genuinely unclear between task
   and todo (or defect), ask: *"Should this be a defect, a task, or a todo?"*
2. **Operation** — view / ask about it, create, update (status, state, priority, reassign,
   dates…), or comment.

Then go to Step 2, and after that to the section for the operation.

---

## Step 2 — Resolve the current user

Call `get_user_details_by_id_or_email_or_unique_key` with `identifier` = `userId` and
`companyId` from config. Keep:

- `empName` → **current user's name** (used for `createdBy`, `assignedBy`, `updatedBy`,
  `commentedBy`)
- `userId` from config → `userId` on every write

---

## Assignee picker (used by create and reassign)

**Always call `get_users_assigned_to_project`** (`projectId` from config) before talking
about the assignee. Never invent users, never add an "Other" option.

**If the user already named someone** ("assign to Priya"): match that name
(case-insensitive, first name or full `empName`) against the returned list.
- **Exactly one match** → use it, and show the assignee in the confirmation table so the
  user can still correct it.
- **Zero or several matches** → say so and show the table below.

**Otherwise**, show every returned user and ask the user to pick:

| # | Name | Email | Role |
|---|---|---|---|
| 1 | … | … | … |

*"Who should this be assigned to? Pick a number."* — ask even when only one user is listed.

From the chosen row:
- `empName` → `assignedTo`
- `userId` → `assignedToUUID`

**Empty list** → tell the user no one is assigned to this project, ask for a name or email,
and resolve it with `get_user_details_by_id_or_email_or_unique_key` (`companyId` from
config). Use that response's `empName` / `userId` the same way.

**Tool error** → report the error and stop. Don't fall back to a free-text assignee.

---

## Module and feature (create only)

`create_defect` and `create_task` take `module` and `feature` as **UUIDs**.

- Value is already a UUID (e.g. from a `failed_cases` entry, or `moduleId` / `featureId`
  on it — prefer those when present) → use it as-is.
- Value is a name or unique key (e.g. `"Authentication"`, `"FEAT-0042"`) → resolve with
  `get_module_id_by_name_or_unique_key` / `get_feature_id_by_name_or_unique_key` and use
  the returned `.id`.
- Nothing known → ask the user for the module and feature **names**, then resolve.
  - **Defect:** both are required.
  - **Task:** pass `null` only if the user explicitly says the task has no module/feature.
  - **Todo:** skip this section — todos have no module or feature.

---

## Find an item and read its comments (used by view, update, comment)

1. Search with `get_defects_with_filters` / `get_tasks_with_filters` /
   `get_todos_with_filters` (`projectId` from config, `identifier` = the unique key or
   title words the user gave).
   - **One result** → use it.
   - **Several** → show `# | Key | Title | Status | Assignee` and ask which one.
   - **None** → say so and ask for the unique key (e.g. `DF-123`, or the task's / todo's
     key). If the user may have the type wrong ("the task" that's really a todo), search
     the other kind too before asking.
2. Keep the result's `id` (item UUID) and current field values.
3. Call `get_comments_for_defect` / `get_comments_for_task` / `get_comments_for_todo`
   with `id`. A "No comments found" message is a normal result, not an error.

When several items match a broad question ("what's open on checkout?"), fetch comments
for the items you actually report on — up to ~10; if there are more, say so and offer
to dig into specific ones.

---

## View / answer questions about a defect, task, or todo

No confirmation needed — this is read-only.

1. **Find the item and read its comments** (section above). For a defect, also call
   `get_defect_description_or_steps` when the question needs the full description or
   repro steps.
   **Also fetch history** (`get_history_of_task_or_defect_or_todo`, `identifier` = item
   UUID, `itemType` = `defect` / `task` / `todo`)
   when the question is about *how it got here*: who changed / reassigned / reopened it,
   when the status changed, how long it has been in a status, or "what happened with
   this?". Skip it for a plain "what's the status?".
2. **Answer from fields, comments (and history, if fetched) together:**
   - Current fields: key, title, status, state, priority, assignee, target date.
   - What the comments add, newest first, attributed by name and date
     ("Rahul, 3 Dec: fix merged, waiting for build 4.2.1").
   - Open questions or blockers raised in comments that nobody has answered yet.
   - From history: a short timeline of the changes that matter (status, assignee,
     priority) with who and when — e.g. "Reopened twice: 28 Nov by Priya, 4 Dec by
     Rahul". Skip noise like description typo edits unless asked.
3. **Point out mismatches; don't fix them silently.** If a comment contradicts the
   fields (e.g. a comment says "verified on staging" but status is still `In Review`),
   say so and offer an update. Only change it after the user agrees, via **Update**.

Summarise long threads; quote a comment verbatim only when its exact wording matters
(an error message, a build number, a decision).

---

## Create a defect

Run the **assignee picker** and **module/feature** sections, then draft:

| Field | Guidance |
|---|---|
| `title` | Short, specific summary (≤ 120 chars) |
| `description` | Root cause, failing step, trace excerpt, environment, run name/ID |
| `priority` | **Required — you choose** using the rubric below. Never default to Minor |
| `dependency` | Comma-separated test-case unique keys, no spaces: `TC-89765,TC-89099` |
| `testMode` | `Web`, `API`, `Mobile`, or `CLI` |
| `testType` | `Automation` for automated test failures; `Manual` otherwise |
| `rootCause` | Default `Other`; more specific when clear from triage |

Name fields: `createdBy` = current user. `assignedBy` = `createdBy` (the tool fills it
in if omitted). `updatedBy`, `developedBy`, `verifiedBy`, `automatedBy`, `reviewedBy` =
current user's name unless the user names someone else.

Leave `status`, `state`, `sprint`, and `story` unset unless the user specifies them.

### Priority rubric (explain the choice in the confirmation table)

| Priority | Use when |
|---|---|
| **Blocker** | Workflow or release blocked; no workaround; crash, data loss, security hole, payment/auth fully broken |
| **Critical** | Core feature unusable for most users; widespread failures; production-down class |
| **Major** | Important feature broken but a workaround exists; one critical path fails; wrong data from a key API |
| **Minor** | Cosmetic, edge case, flaky locator, low-traffic path, minor wording mismatch |

When test-case `severity` is known from `failed_cases`, use it as a starting point
(Blocker→Blocker, …) but override it if the analysis shows different real-world impact.

### Confirm, then create

| Field | Value |
|---|---|
| Title | … |
| Priority | Major — checkout blocked, workaround via cart page |
| Assignee | Priya Sharma |
| Module / Feature | Checkout / Payment |
| Linked test cases | TC-101, TC-102 |

On "yes", call `create_defect` with:

```
title, description, priority, assignedTo, assignedToUUID, userId, createdBy, assignedBy,
updatedBy, developedBy, verifiedBy, automatedBy, reviewedBy, module, feature,
projectId, companyId
```

plus any of `dependency`, `testMode`, `testType`, `rootCause`, `environment`, `browser`,
`comments`. Report the defect's `uniqueKey`, title, assignee, and linked test cases.

---

## Create a task

Run the **assignee picker** and **module/feature** sections, then collect:

| Field | Guidance |
|---|---|
| `title` | Short, action-oriented (≤ 120 chars) |
| `description` | Required — what needs doing and why; acceptance notes if given |
| `priority` | `Minor` / `Major` / `Critical` / `Blocker` — tool default is Minor; pick higher if the request implies urgency |
| `testMode` | `Web` (default), `API`, `Mobile`, `CLI` |
| `startDate` / `targetDate` | `dd-mm-yyyy`. Defaults: today / today + 3 days. Convert anything the user says ("next Friday") to this format |
| `effort`, `dependency`, `sprint`, `story` | Only if the user gives them |

Name fields: `createdBy` = current user; `assignedBy` = `createdBy` (auto-filled if null).
`updatedBy`, `developedBy`, `verifiedBy`, `automatedBy`, `reviewedBy` are required
arguments — pass `null` unless the user names someone.

Confirm with a table (title, priority, assignee, module/feature, start/target dates).
On "yes", call `create_task` with:

```
title, description, priority, testMode, assignedTo, assignedToUUID, userId, createdBy,
assignedBy, updatedBy, developedBy, verifiedBy, automatedBy, reviewedBy, module, feature,
projectId, companyId
```

plus any optional fields collected. Report the task's `uniqueKey` (when returned), title,
and assignee. If the user also wants a comment on the new task, post it afterwards
with `add_comment_to_task`. Leave `comments` on `create_task` empty — the backend
doesn't accept comments at create time.

---

## Create a todo

Run the **assignee picker** (skip module/feature), then collect:

| Field | Guidance |
|---|---|
| `title` | Short, action-oriented (≤ 120 chars) |
| `description` | Required — what to do; one line is fine for a todo |
| `priority` | `Minor` (default) / `Major` / `Critical` / `Blocker` — only raise it if the request implies urgency |
| `startDate` / `targetDate` | `dd-mm-yyyy`. Defaults: today / today + 3 days. Convert "by Friday" etc. to this format |
| `effort`, `dependency` | Only if the user gives them |

"Remind me to…" / "add a todo for me" → the assignee is the current user: still run the
picker's name match against the project list (to get their `userId` as
`assignedToUUID`), but don't show the full table unless the match fails.

Name fields: `createdBy` = current user; `assignedBy` = `createdBy` (auto-filled if null);
`updatedBy` is a required argument — pass `null`.

Confirm with a table (title, priority, assignee, target date). On "yes", call
`create_todo` with:

```
title, description, priority, assignedTo, assignedToUUID, userId, createdBy,
assignedBy, updatedBy, projectId, companyId
```

plus any optional fields collected. Report the todo's `uniqueKey`, title, status, and
assignee. If the user also wants a comment on the new todo, post it afterwards
with `add_comment_to_todo`. Leave `comments` on `create_todo` empty — the backend
doesn't accept comments at create time.

---

## Update a defect, task, or todo

### 1. Find the item and read its comments

Follow **Find an item and read its comments**. Before proposing the change, check the
comments for anything that bears on it and mention it in the confirmation step, e.g.:
- the user wants `Done` but the latest comment reports the fix failing on staging;
- the user wants to reassign to Rahul but Rahul commented that he's out this week;
- a comment already asks for exactly this change (say so — it supports the update).

Mention it, don't block on it: the user decides.

Also fetch history before an update when it would change the picture: the item has been
reopened before, the user is reassigning it (who has already held it?), or a comment
and the fields disagree and you need to know which came last.

### 2. Collect the changes

Allowed values — use these exactly:

| Field | Defect | Task and Todo |
|---|---|---|
| `state` | Open, Inprogress, Reopened, Closed, Rejected | same |
| `status` | Assigned, Planned, Fix Inprogress, In Review, In Test, Bug Reproduced, Fix Failed, Fixed, Verified, Automated, Done, Duplicate, Not a Bug, Won't Fix | Assigned, Planned, Work Started, In Review, In Test, Reassigned, Need Rework, Back to Dev, Fixed, Verified, Automated, Done, Won't Do |
| `priority` | Minor, Major, Blocker, Critical | same |
| `targetDate` | `dd-mm-yyyy` | same |

`update_todo` can only change `state`, `status`, `priority`, `assignedTo`, and
`targetDate`. If the user asks to change anything else on a todo (title, description…),
say the tool can't and suggest editing it in the platform.

If the user's wording doesn't map cleanly to one value ("mark it started"), propose the
closest value and confirm it in the table. Never send a defect status to a task or todo,
or the other way round.

### 3. Resolve `assignedToUUID` (always required)

- **Reassigning** → run the **assignee picker**; send the new `assignedTo` +
  `assignedToUUID`.
- **Not reassigning** → keep the current assignee:
  1. Use `assignedToUUID` from the search result if it's present.
  2. Otherwise call `get_users_assigned_to_project` and match the result's current
     `assignedTo` name. Exactly one match → use that `userId`.
  3. No match → show the picker table and ask: *"I couldn't find the current assignee
     (‹name›) in the project list — who should it stay assigned to?"*

  Leave `assignedTo` unset (null) when not reassigning.

### 4. Confirm, then update

Show only what changes:

| Field | Current | New |
|---|---|---|
| Status | In Review | Fixed |
| Assignee | Priya Sharma | Rahul Verma |

If step 1 turned up a relevant comment, put it under the table:
*"Note: Priya commented on 4 Dec that the fix still fails on Safari."*

On "yes", call `update_defect` / `update_task` / `update_todo` with: `id`, the changed
fields, `updatedBy` = current user, `assignedToUUID`, `companyId`, `userId`. For defects
and tasks, pass `null` for `developedBy`, `verifiedBy`, `automatedBy`, `reviewedBy`
unless the user is changing them (todos don't have these fields).
Unset/null fields are left as they are; the tool merges onto the item's current state.

Report: item key, and each field's new value.

---

## Comment on a defect, task, or todo

1. **Find the item and read its comments** (section above). If an existing comment
   already says the same thing, point it out and ask whether to post anyway. If the new
   comment replies to someone, mention their name in the text.
2. `commentedBy` = current user's `empName` (Step 2) unless the user explicitly says to
   post as someone else (then resolve that person through the picker and use their
   `empName`).
3. Use the user's comment text as given. If you drafted it (e.g. summarising a test run),
   show the full text.
4. Confirm: *"Post this comment on ‹key› as ‹name›?"* plus the text.
5. On "yes", call `add_comment_to_defect` / `add_comment_to_task` / `add_comment_to_todo`
   with `issueId` = item UUID, `commentText`, `commentedBy`.

---

## From test-run analysis — group unique failures into defects

Use this when the user confirms defect creation after `analyze-run` / `failure-analyst`.

1. **Group failures by root cause** — same assertion, same missing element, same API
   error = one group. Normalise trace text before comparing (strip timestamps, run IDs,
   volatile URLs).
2. **One defect per group** — 3 cases failing for one reason = 1 defect.
3. **`dependency`** — comma-join every `uniqueKey` in the group (from `failed_cases` in
   `fetch_test_run_results`). Skip cases without a key.
4. **Title** — the shared failure, e.g. `Login button not found on checkout page`.
5. **Description** — all affected case names and keys, the shared root cause, one
   representative trace, and the run name/ID.
6. **Skip non-defect failures** (auth/setup, missing test data, network timeouts) unless
   the user asks to log them.
7. **Assignee** — run the picker once; ask whether one assignee applies to all defects or
   whether to pick per row.
8. **Confirm** the whole plan before creating anything:

   | # | Title | Test cases | Priority (rationale) | Assignee |
   |---|---|---|---|---|
   | 1 | … | TC-001, TC-002 | Major — checkout blocked | … |

   Let the user adjust assignee/priority, then create each row as in **Create a defect**.

---

## Examples

**"Create a task to update the login test data, assign it to Priya"**
→ current user via config → `get_users_assigned_to_project` → one "Priya" match → ask for
module/feature names, resolve → confirmation table → `create_task`.

**"Reassign DF-1042 and mark it In Test"**
→ `get_defects_with_filters(identifier="DF-1042")` → picker table, user picks #3 →
diff table (Status: Fixed → In Test, Assignee: A → B) → `update_defect`.

**"Move task TK-210 to Work Started"**
→ `get_tasks_with_filters` → current assignee kept (UUID from the result, or matched in the
project list) → diff table → `update_task`.

**"What's the latest on TK-210?"**
→ `get_tasks_with_filters` → `get_comments_for_task` → fields + comment summary
("Status Work Started, Priya. Latest comment, 5 Dec, Priya: blocked on test data from
the API team") → offer an update if a comment contradicts the fields.

**"Why was DF-1042 reopened?"**
→ find DF-1042, read comments → `get_history_of_task_or_defect_or_todo(itemType="defect")` →
"Moved Fixed → Reopened by Priya on 4 Dec; her comment the same day says the fix fails on
Safari."

**"Remind me to review the regression report by Friday"**
→ todo → current user matched in the project list → targetDate = Friday (dd-mm-yyyy) →
confirmation table → `create_todo`.

**"Mark my todo about the regression report as done"**
→ `get_todos_with_filters(identifier="regression report")` → `get_comments_for_todo` →
diff table (Status → Done) → `update_todo`.

**"Add a comment on DF-1042: fixed in build 4.2.1, please retest"**
→ find DF-1042, read its comments → `commentedBy` = current user → confirm →
`add_comment_to_defect`.
