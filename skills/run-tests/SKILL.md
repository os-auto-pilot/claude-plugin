---
name: run-tests
description: Run a single test case by its name or unique key, wait for completion, and present a structured pass/fail report. Handles Web, API, Mobile and Performance test cases — Web and Mobile runs ask where to run (this computer is recommended), and Mobile also needs the app — Performance runs additionally collect a load profile (virtual users, ramp pattern, duration, capped at 3 minutes). Use when the user asks to run, execute, load-test or test a specific test case. Only one test case can run at a time — the backend enforces this.
---

# Run Test Case

Execute a test case on the autopilot backend, wait for it to complete, and report results in a consistent format.

> **IMPORTANT — One at a time:** The backend allows only **one test case execution per user at a time**. Never attempt to run multiple test cases in parallel. If the user asks to run several, run them sequentially one after the other, or confirm with the user which to run first.

---

## Step 1 — Resolve the test case UUID **and its test mode**

The user will provide a test case name or unique key (e.g. `TC-0042` or `"Login with valid credentials"`).

Call `get_test_cases_with_filters` with `nameOrUniqueKey` set to what the user gave — it matches
on either, and returns the `testMode` you need in Step 2 alongside the UUID.

- If exactly one result → use its `id` and `testMode`. Proceed.
- If multiple results → show the list (name + uniqueKey + testMode) and ask the user to confirm which one.
- If no results → tell the user no matching test case was found. Stop.

> **Read `testMode` off the result — never guess it from the name.** A test case called
> "Load test checkout" may well be a `Web` case, and "API smoke" may be a `Performance` one.
> Step 2 branches on this value, so getting it from the backend matters.
>
> When a search returns **more than 10** results the tool switches to a compact output shape
> that omits `testMode`. If that happens, narrow the search (add the unique key, or pass
> `testMode`) rather than proceeding without it.

---

## Step 2 — Collect run parameters

You need:

| Parameter | How to get it |
|-----------|--------------|
| `envId` | Call `get_environments_assigned_to_user`. List all returned environments by name and ask the user to choose one — always ask, even if only one exists. |
| `browserType` | Default `Chrome`. Ask only if the user has specified a different browser. |
| `userId` | Read `userId` from `config.json` in the project folder. If it is missing, ask the user. |
| `platform` | `Web` and `Mobile`: the user chooses, see Step 2b. `API` and `Performance`: leave it out; they run on the Oniesoft server. |

**If `testMode` is `Performance`, also do Step 2a. If it is `Web` or `Mobile`, also do
Step 2b.** For `API`, skip straight to Step 3. Load-profile fields are only for `Performance`; `apkId` is only for `Mobile`.

---

## Step 2a — Load profile (Performance test cases only)

Virtual users, ramp pattern, and duration are **execution config, not part of the authored
steps** (see `performance-testing/SKILL.md`) — they are chosen here, at run time.

**Show the defaults first and let the user accept them in one step.** Don't interrogate the
user field by field; present the profile and ask a single question:

> This is a **Performance** test case. It will run with the default load profile:
>
> | Setting | Default |
> |---|---|
> | Virtual users | **100** |
> | Ramp pattern | **linear** |
> | Duration | **1m** |
>
> Continue with these, or change them? (max duration **3 minutes**)

- **User accepts** → call `run_test_case` **omitting** `virtualUsers`, `rampPattern`, and
  `duration` entirely. The backend applies exactly these defaults. Do not pass them explicitly
  just to restate the defaults.
- **User overrides some or all** → pass only the fields they changed; omit the rest.
- **User already gave values in their original request** (e.g. "run TC-08983 with 500 users for
  2 minutes") → use those, show the resulting profile back for confirmation, and don't re-ask
  what they already answered.

**Accepted values:**

| Field | Accepted | Notes |
|---|---|---|
| `virtualUsers` | integer `1`–`50000` | |
| `rampPattern` | `linear`, `incremental`, `waved` | Case-insensitive — `Linear` is normalized for you |
| `duration` | `<int>s` / `<int>m` / `<int>h`, or a bare integer of seconds | e.g. `30s`, `2m`, `180` |

### Duration limit — hard stop at 3 minutes

**If the user asks for a duration longer than 3 minutes, do not start the run.** Do not silently
clamp it to 3 minutes, and do not call `run_test_case` "to see what happens" — tell the user:

> A duration of `<what they asked for>` exceeds the 3-minute limit for load tests started from
> this plugin. For longer runs, use the Autopilot portal: https://www.osautopilot.com

Then stop, or offer to re-run within the limit if they want. This applies to every equivalent
form of the same value — `4m`, `240`, and `1h` are all over the limit.

`RunTestCaseInput` enforces this too, so an over-limit value raises a validation error naming
the portal rather than reaching the backend. Treat that as a backstop, not the primary path —
catching it here means the user gets a clear answer instead of a tool error.

---

## Step 2b — Where to run (Web and Mobile)

**Always ask where to run**, unless the user already said so. Call `get_run_locations` with the
test case's `testMode` (and `get_mobile_apps` for Mobile), then ask for everything that is
missing in **one** question: where to run, the environment and, for Mobile, the app.

Show the places in the order returned, this computer first and marked as recommended:

> Where should it run?
> 1. **This computer (Recommended)** — you can watch it run
> 2. Oniesoft server — runs in the background *(Web only)*
> 3. BrowserStack: Chrome latest on Windows 11

- **This computer** → do "Run on this computer" below. Its `platform` comes from there.
- **Any other place** → pass its `platform` value unchanged to `run_test_case`.
- `sauce-labs` and `browser-stack` run on the company's account and may use paid minutes. Say so.
- A BrowserStack browser for Web brings its own browser, so `browserType` doesn't apply.
- `bookToUse: true` → mention that the platform marks the device "Book to Use", and ask
  whether they have it booked.
- **Mobile app:** the `id` from `get_mobile_apps` is `apkId`. One app → suggest it and ask for a
  quick OK. Several → the user chooses. None → they must upload one in the Oniesoft web app; stop.
- **Mobile app and device must match:** Android app on an Android device, iOS app on an iPhone
  or iPad. The device name usually tells you; if not, ask.

### Run on this computer

1. **Mobile only:** call `check_local_setup` with the `apkId`. Show the devices for the app's
   operating system with name, OS version and state, and let the user choose. If there are none,
   pass on `notes` and stop. Web needs no device, so skip this.
2. Call `start_local_setup` with the `testMode`, and with **no** `confirmedDownloads`. For Web add
   the `browserType`; for Mobile add the device's `id` and the `apkId`.
   - `needs_confirmation` → list what would be downloaded and ask. Call again with only the
     items the user agreed to. **Never confirm a download yourself.** If they decline, offer
     another place to run.
   - `starting` → call it again; emulators can take a few minutes.
   - `needs_app` → ask for the app file, then call again with `appPath`.
   - `failed` → pass on `message`. Don't work around it with shell commands.
   - `ready` → pass on any `warnings` and use the returned `platform` in Step 3.
3. **Web:** tell the user a browser window will open, and not to use or close it during the test.
4. After the results, ask whether to stop what was started. If yes, call `stop_local_setup`.
   Leave it running if more tests will follow.

---

## Step 3 — Start execution

Call `run_test_case` with the resolved UUID and parameters — plus the load profile from Step 2a
if, and only if, this is a `Performance` test case and the user changed something.

- On success → confirm to the user: *"Test case execution started. Waiting for results…"*
  For a Performance run, restate the profile actually in effect (e.g. *"…with 250 virtual users,
  waved ramp, 2m"*) so the user can see what the run is doing.
- On failure → surface the error verbatim. **Do NOT call `wait_for_test_execution_completion`.** Stop.

---

## Step 4 — Wait for completion

Call `wait_for_test_execution_completion` with the test case UUID.

One call waits up to about 3.5 minutes, then returns one of:

- `Pass`, `Fail`, `Skip` or `Aborted` → finished. Go to Step 5.
- `In Progress` → still running, which is normal for long tests. Call the tool again. **Never
  call `run_test_case` again.** After about 20 minutes in total, tell the user it is still
  running and ask whether to keep waiting.

If `message` is set, include it in the report: it explains a result that has no trace.

---

## Step 5 — Present results

Always present results in this exact format, regardless of pass or fail:

---

### Test Execution Report

**Test Case:** `<name>`
**Status:** ✅ Pass / ❌ Fail / ⏭️ Skip / ⚠️ Aborted
**Duration:** `<executeTime>`

For a **Performance** run, add one line under the header recording the profile the run actually
used, so the numbers below are interpretable:

**Load Profile:** 250 virtual users · waved ramp · 2m

#### Step Results

Parse the `traceStack` field from the execution result. The trace contains one line per step.

**Before rendering the table**, scan the trace for any UUID-style element references (e.g. `el:3fa85f64-5717-4562-b3fc-2c963f66afa6` or bare UUIDs in step descriptions). Collect all unique UUIDs, then call `fetch_element_details_by_id` once with the full list to resolve names in parallel. In the table, replace every UUID with the resolved element `name` (e.g. `el:login_button`). If a UUID cannot be resolved, leave it as-is.

Present as a table:

| Step # | Step Name / Action | Output / Message | Status |
|--------|--------------------|-----------------|--------|
| 1      | navigate to "/login" | Navigation successful | ✅ Pass |
| 2      | enter "user@example.com" in "el:email_textbox" | Value entered | ✅ Pass |
| 3      | click on "el:login_button" | Element not found | ❌ Fail |

If the trace format does not split cleanly into a table, present it as a formatted code block instead — never omit it.

---

## Step 6 — Failure analysis (only if status is Fail)

For `Aborted`, say that someone or something stopped the run, and offer to run it again. Don't
analyze it as a product failure or offer a defect.

When one or more steps failed, provide a structured failure analysis immediately after the table.

### Failure Analysis

**Failed Step(s):** List each failed step number and action.

**Root Cause:**
Analyze the error message from the trace and provide a specific explanation. Do not use generic language like "the element was not found" — explain *why* it wasn't found based on the trace (wrong selector, page not loaded, auth redirect, etc.).

State only a cause the trace shows. Otherwise call it a possible cause and say what would
confirm it. A re-run that passes proves the failure was intermittent, not why it happened.

**Mobile, element not found:** the trace can't tell a wrong locator from an app that closed.
Android can close an app mid-test, for example while the Play Store updates WebView on a
freshly started emulator. So before you blame the locator or the waits, or suggest changing the
test, ask whether it passed before with the same steps and offer one re-run. If it fails again
at the same step, look at the locator.

**Frontend vs Backend Classification:**

| Signal in trace | Classification |
|----------------|----------------|
| Element not found (mobile: after the check above), selector mismatch, unexpected redirect, page layout issue | **Frontend defect** |
| HTTP 4xx/5xx from API call, unexpected API response, assertion on API return value | **Backend defect** |
| Network timeout, environment unreachable | **Infrastructure / environment issue** |
| Step order issue, wrong test data, assertion on wrong value | **Test case defect** |

State clearly: **This appears to be a [Frontend / Backend / Infrastructure / Test case] defect.**

**Recommended Fix:**
Provide 1–3 concrete, actionable recommendations. For example:
- "The CSS selector `button.submit-btn` may have changed — check the latest DOM and update the element locator."
- "The API returned 401 on step 3 — verify the login util is running before this step and that test credentials are valid."
- "The element `el:error_banner` was not found — the validation message may have a different `data-testid` in the current build."

**Offer a fix:** if the verdict is **Test case defect** (or a frontend failure caused by a
changed locator), ask:

> Do you want me to update this test case and re-run it?

Yes → follow `skills/update-test-case/SKILL.md` (it ends by offering the re-run).
For a real **Frontend / Backend defect**, offer defect creation instead — don't edit the test.

---

## Error handling

| Error | Action |
|-------|--------|
| `run_test_case` returns error | Surface verbatim. Do NOT call wait. Stop. |
| `wait_for_test_execution_completion` returns `In Progress` | Not an error. Call it again (Step 4); don't restart the test. |
| `Fail` with no trace, and the environment's URL is `localhost` | Likely cause: the Oniesoft agent checks that URL from where **it** runs before it opens a browser, even for a run on this computer, and there `localhost` is not the user's computer. Say so, and suggest an environment whose URL the agent can reach. Don't just ask whether their app is running. |
| UUID resolution finds no match | Tell the user, list any partial matches, stop. |
| Multiple test cases match the name | Show the list and ask the user to confirm. |
| Duration over 3 minutes | Don't run. Point the user to https://www.osautopilot.com (see Step 2a). |
| Validation error naming the portal | You passed an over-limit duration — Step 2a should have caught it. Relay the limit and the portal link; don't retry with a clamped value unless the user asks. |
| `virtualUsers` out of range (1–50000) | Report the accepted range and ask for a value within it. |
| "This is a Web/Mobile test case, so nothing was started" | Do Step 2b for whatever it says is missing, then run again. |
| Tunnel or Appium server is not running | Only for this computer. Do "Run on this computer" in Step 2b, then retry. |
| Load-profile fields rejected on a non-Performance case | You sent a load profile for a `Web`/`API`/`Mobile` case. Re-run without those fields. |
