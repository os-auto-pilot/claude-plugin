---
name: create-tests
description: Quick path — turn a short feature description into a few saved test cases without writing markdown files. Use ONLY when the user explicitly wants to skip the full three-phase flow. For a requirement document, Swagger spec, codebase or a larger batch, use the analyze-requirements skill instead.
---

# Create Oniesoft test cases — quick path

You write the test cases yourself and save them with `save_claude_test_cases`. The backend
does not interpret plain English: every step must already be in autopilot step format.

This is the short form of `analyze-requirements` → `push-to-autopilot`. Same rules, but the
draft stays in the chat instead of in markdown files. More than about five test cases, or a
real requirement document → switch to `analyze-requirements`.

## 1 — Agree on the target

- **Test mode:** `web`, `api` or `mobile` (native Android/iOS). Never default a native-app
  request to `web`. For load tests use the `performance-testing` skill.
- **Module and feature:** required. Resolve them with `get_module_id_by_name_or_unique_key`
  and `get_feature_id_by_name_or_unique_key`. If one doesn't exist, ask before creating it.
- **IDs:** read `projectId`, `companyId` and `userId` from the project's `config.json`. Ask
  the user for any that are missing.

## 2 — Draft

Read the `analyze-requirements` skill and follow its rules for step format (Step 2c, which
loads the step templates), locators per test mode, random data and utils. Then:

- One test case per scenario, so each can be run on its own.
- Call `fetch_util_details` first and reuse an existing util (e.g. login) where one fits.
- Never invent locators. Without a codebase or recording, a web element needs the
  `element-discoverer` agent, so suggest the full flow. For mobile, use the literal
  `selector` for both CSS and XPath.

## 3 — Preview and confirm

Show each test case's name, steps, elements and test data. Save only after an explicit yes.

## 4 — Save

Follow the `push-to-autopilot` skill for the author's display name (its Step -1), the
`save_claude_test_cases` payload, and its "Known backend quirks".

## 5 — Report

- Give the created IDs, and compare the count returned with the count sent: the backend can
  drop test cases without an error.
- Offer to run them with the `run-tests` skill (web, API and performance).
- On an error, show it verbatim. 401 = API key missing or expired; 403 = the key lacks the
  `generate` scope.
