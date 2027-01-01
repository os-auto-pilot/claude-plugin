"""MCP tool definitions for the Oniesoft test platform.

Each tool is a thin, typed wrapper over a backend REST endpoint. Tools fill in
the project/user defaults from the environment when the caller omits them, so
the model can call them with minimal arguments.
"""

from __future__ import annotations

import asyncio
from enum import unique
import json
import os
import time
from typing import Any, List, Literal, Optional, Union
import uuid

from mcp.server.fastmcp import FastMCP

from server.request_response_model import *

from . import client, local_mobile, step_diff

# Claude Code does not load a plugin's CLAUDE.md for users, so the rules that apply in
# every conversation live here: MCP clients pass these instructions to the model. Keep them
# under 2,048 characters (Claude Code cuts the rest) and keep workflow detail in the skills.
SERVER_INSTRUCTIONS = """\
Rules for the Oniesoft Auto-Pilot tools:

- IDs: read companyId, projectId and userId from `config.json` in the user's project folder and pass them explicitly. If one is missing, ask the user. Never invent or zero-fill an ID, and never search credential or settings files for it.
- Access: use only these MCP tools. Never call the Oniesoft APIs directly and never read or ask for the API key. If no tool covers a request (e.g. epics, stories, sprints), say it isn't supported yet and point to the Oniesoft web app.
- Names: created_by, userName, uploaded_by and other author fields take a display name: `empName` from get_user_details_by_id_or_email_or_unique_key. Never an email or UUID; the backend can drop the whole batch without saying why.
- Running a test case, or explaining why a single one failed: load the run-tests skill first and follow it.
- Web and Mobile runs: always ask where to run unless the user said so. Offer this computer (Local) first, as recommended.
- Mobile "element not found": the app may have closed mid-test, which the trace doesn't show. Ask if the test passed before and offer one re-run before blaming the locator, the waits or the setup, or suggesting test changes.
- Test-run analysis (why it failed, comparing runs, stack traces): delegate to the auto-pilot:failure-analyst subagent.
- Defects, tasks and todos: delegate to the auto-pilot:defect-creator subagent, or follow the manage-defect-or-task skill through its confirmation step before any create, update or comment. When discussing an existing item, read its comments too.
- Updating test cases or utils: follow the update-test-case skill through its diff and confirmation. Never edit a test to hide a real product defect. List a util's dependents before changing it.
- get_autopilot_steps: only as part of the analyze-requirements skill.
- Utils: check fetch_util_details for one to reuse before creating. Save utils before the test cases that use them, reference them by UUID, and never call a util from another util.
"""

mcp = FastMCP("auto-pilot plugin", instructions=SERVER_INSTRUCTIONS)


_MISSING_ID_HELP = (
    "No {field} given and no default configured. Read the `config.json` file in "
    "the project's root directory (the folder you're working in, not the plugin "
    "directory) and pass its `{field}` value explicitly as the `{field}` argument "
    "to this tool. Do not search `.credentials.json` or `settings.json` for this — "
    "those don't contain it."
)


def _project(project_id: uuid.UUID | None) -> str:
    if project_id:
        return str(project_id)
    pid = client.default_project_id()
    if pid:
        return str(uuid.UUID(str(pid)))
    raise ValueError(_MISSING_ID_HELP.format(field="projectId"))


def _user(user_id: uuid.UUID | None) -> str | None:
    if user_id:
        return str(user_id)
    uid = client.default_user_id()
    if uid:
        return str(uuid.UUID(str(uid)))
    return None


# Cap on concurrent write requests (test case / util updates, element creation)
# so a large batch doesn't hammer the backend.
MAX_PARALLEL_WRITES = 5


async def _gather_limited(items, worker) -> list[Any]:
    """Run ``worker`` over ``items`` with at most MAX_PARALLEL_WRITES in flight.
    Results keep input order. Workers are expected to report failures inline."""
    sem = asyncio.Semaphore(MAX_PARALLEL_WRITES)

    async def _run(item):
        async with sem:
            return await worker(item)

    return list(await asyncio.gather(*(_run(i) for i in items)))


# --------------------------------------------------------------- generation ----
@mcp.tool()
async def get_autopilot_steps(test_mode: str) -> list[dict]:
    """Return the complete list of supported autopilot step templates for a given test mode.

    ⚠️  SKILL-SCOPED TOOL — only call this from within the /analyze-requirements skill,
    during Step 2c (parallel extraction) BEFORE writing any autopilot steps.
    Do NOT call this tool in any other context or skill.

    Args:
        test_mode: "web", "mobile", or "api"

    Returns:
        List of step definitions — each has "name", "description", "step" (the exact
        template string to use), and "keywords". Write autopilot steps using ONLY
        the "step" templates returned here.
    """
    payload = {"test_mode": test_mode}
    resp = await client.get_platform("/api/test-steps", params=payload)
    if resp["status_code"] != 200:
        raise ValueError(f"Failed to fetch autopilot steps: {resp['data']}")
    return resp["data"]["test_steps"] if "test_steps" in resp["data"] else []


@mcp.tool()
async def save_claude_test_cases(
    request: CreateTestCaseFromClaudeRequest,
) -> dict[str, Any]:
    """Persist test cases that Claude authored in Phase 1/2 — NO LLM re-analysis.

    Use this after /analyze-requirements + element-discoverer
    have produced fully structured test cases. The backend only creates elements with
    real selectors and validates step syntax; it does NOT re-interpret the content.

    input: CreateTestCaseFromClaudeRequest with test_cases, module, feature, test_mode, project_id, user_id, browser_type, platform, env_id, apk_id

    Returns the created test case ids and counts.
    """
    uid = _user(request.user_id) or ""
    payload = {
        "test_cases": [tc.model_dump(mode="json") for tc in request.test_cases],
        "module": request.module,
        "feature": str(request.feature),
        "test_mode": request.test_mode,
        "project_id": _project(request.project_id),
        "user_id": uid,
        "created_by": request.created_by,
        "browser_type": request.browser_type,
        "platform": request.platform,
        "env_id": request.env_id,
        "apk_id": request.apk_id,
    }
    return await client.post_platform("/api/test-cases/create-from-claude", payload)


@mcp.tool()
async def create_test_case_from_defect(
    defect_id: str,
    project_id: Optional[uuid.UUID] = None,
    user_id: Optional[uuid.UUID] = None,
) -> dict[str, Any]:
    """Generate a test case from an existing defect/bug id by pulling its details
    and reproducing it as a test.
    """
    payload = {
        "defectId": defect_id,
        "projectId": _project(project_id),
        "userId": _user(user_id) or "",
        "token": "",
    }
    return await client.post_platform("/api/test-cases/create-from-defect", payload)


# ----------------------------------------------------------------- analysis ----
@mcp.tool()
async def fetch_test_run_results(test_run_id: str) -> dict[str, Any]:
    """Fetch all test case results for a completed test run directly from the backend.

    Paginates through all results and returns aggregated stats plus a list of
    failed cases (with IDs and names) ready to pass to fetch_test_run_failure_details.

    Returns:
        run_name, overall totals (total/pass/fail/skip), breakdowns by feature /
        module / severity / test_mode / author, and failed_cases list.
    """
    page = 0
    all_cases: list[dict] = []
    run_name = "Unknown Run"

    while True:
        params = {
            "query": "",
            "testMode": "",
            "featureName": "",
            "moduleName": "",
            "author": "",
            "severity": "",
            "testType": "",
            "status": "",
            "jiraIssueFixed": "false",
            "page": page,
            "size": 25,
        }
        resp = await client.get_backend(
            f"/testrun/v1/{test_run_id}/ordered-test-cases", params=params
        )
        if resp["status_code"] != 200:
            raise ValueError(f"Failed to fetch test run results: {resp['data']}")

        data = resp["data"]
        content = data.get("content", [])
        if content and run_name == "Unknown Run":
            run_name = content[0].get("testRunName", "Unknown Run")
        all_cases.extend(content)
        if data.get("last", True):
            break
        page += 1

    # Aggregate stats
    totals = {"total": 0, "pass": 0, "fail": 0, "skip": 0}
    by_feature: dict[str, dict] = {}
    by_module: dict[str, dict] = {}
    by_severity: dict[str, dict] = {}
    by_test_mode: dict[str, dict] = {}
    by_author: dict[str, dict] = {}
    failed_cases: list[dict] = []

    def _inc(bucket: dict[str, dict], key: str, status: str) -> None:
        if key not in bucket:
            bucket[key] = {"total": 0, "pass": 0, "fail": 0, "skip": 0}
        bucket[key]["total"] += 1
        if status in bucket[key]:
            bucket[key][status] += 1

    for case in all_cases:
        status = (case.get("status") or "").lower()
        totals["total"] += 1
        if status in totals:
            totals[status] += 1
        _inc(by_feature, case.get("feature", ""), status)
        _inc(by_module, case.get("module", ""), status)
        _inc(by_severity, case.get("severity", ""), status)
        _inc(by_test_mode, case.get("testMode", ""), status)
        _inc(by_author, case.get("author", ""), status)
        if status == "fail":
            failed_cases.append(
                {"id": case["id"], "name": case.get("testCaseName", "")}
            )

    return {
        "run_name": run_name,
        **totals,
        "by_feature": by_feature,
        "by_module": by_module,
        "by_severity": by_severity,
        "by_test_mode": by_test_mode,
        "by_author": by_author,
        "failed_cases": failed_cases,
    }


@mcp.tool()
async def fetch_test_run_failure_details(
    failed_case_ids: list[str],
) -> list[dict[str, Any]]:
    """Fetch trace stacks and step details for a list of failed test case IDs.

    Call this after fetch_test_run_results to get the raw failure data Claude
    needs to identify root causes. Pass the 'id' values from failed_cases.

    Returns a list of dicts: case_id, trace_stack (last 500 chars), test_data, test_steps.
    """
    semaphore = asyncio.Semaphore(10)

    async def _fetch_one(case_id: str) -> list[dict]:
        async with semaphore:
            resp = await client.get_backend(
                f"/testrun/v1/get-test-data-result/{case_id}"
            )
        if resp["status_code"] != 200:
            return [{"case_id": case_id, "error": str(resp["data"])}]
        raw = resp["data"]
        if not isinstance(raw, list):
            raw = [raw] if raw else []
        items = []
        for item in raw:
            if str(item.get("status", "")).lower() != "fail":
                continue
            trace = str(item.get("traceStack") or "")
            test_steps = ""
            trac = item.get("testRunAndCase")
            if isinstance(trac, dict):
                test_steps = str(trac.get("testSteps") or "")
            items.append(
                {
                    "case_id": case_id,
                    "data_id": item.get("id", ""),
                    "trace_stack": trace[-500:] if len(trace) > 500 else trace,
                    "test_data": str(item.get("testData") or ""),
                    "test_steps": test_steps,
                }
            )
        return items

    nested = await asyncio.gather(*[_fetch_one(cid) for cid in failed_case_ids])
    return [item for sublist in nested for item in sublist]


@mcp.tool()
async def fetch_util_details(
    input: GetUtilsWithFiltersInput,
) -> GetUtilsWithFiltersOutput:
    """Search and filter shared utilities (utils) in a project.

    Returns a paginated list of utils matching the provided filters. Useful for
    discovering which utilities are available in a module/feature, or for looking
    up a util by name before referencing it in test steps.
    """
    project_id = _project(input.projectId)
    params: dict[str, Any] = {
        "query": input.query or "",
        "testMode": input.testMode or "",
        "feature": input.feature or "",
        "module": input.module or "",
        "page": input.page,
        "size": input.size,
        "status": str(input.status).lower() if input.status is not None else "false",
        "deleted": str(input.deleted).lower() if input.deleted is not None else "false",
    }
    resp = await client.get_backend(
        f"/utils/v1/get-all-utils/{project_id}", params=params
    )
    if resp["status_code"] != 200:
        raise ValueError(f"Failed to fetch utils: {resp['data']}")
    data = resp["data"]
    return GetUtilsWithFiltersOutput(
        content=[UtilOutput(**item) for item in data.get("content", [])],
        totalElements=data.get("totalElements", 0),
        totalPages=data.get("totalPages", 0),
        page=data.get("number", input.page),
        size=data.get("size", input.size),
        last=data.get("last", True),
    )


# def _format_test_data(entries: List[TestDataEntry]) -> list:
#     if not entries:
#         return []
#     data_dict = {td.field: {"value": td.value, "type": td.type} for td in entries}
#     return [{"data": data_dict}]


@mcp.tool()
async def save_claude_utils(request: CreateUtilFromClaudeRequest) -> dict[str, Any]:
    """Persist utils that Claude identified in Phase 1 — NO LLM re-analysis.

    Call this BEFORE save_claude_test_cases when reusable utils were identified
    during requirement analysis. The returned UUIDs must be used in test case steps
    as: execute util "<uuid>"

    Test data in a util can be overridden by a calling test case using the naming
    convention: <field>_i<N>_<util-uuid> where N is the invocation number (1, 2, ...).
    Override is optional — omitting it uses the util's default test data.

    input: CreateUtilFromClaudeRequest with utils, module, project_id, usernName
    Returns the created util UUIDs and count.
    """
    payload = {
        "utils": [u.model_dump(mode="json") for u in request.utils],
        "module": request.module,
        "project_id": _project(request.projectId),
        "userName": request.userName,
        "user_id": _user(request.user_id),
        "token": request.token,
    }
    return await client.post_platform("/api/utils/create-from-claude", payload)


# from super agent
@mcp.tool("get_feature_id_by_name_or_unique_key")
async def get_feature_id_by_name_or_unique_key(
    input: FeatureIdByNameOrUniqueKeyInput,
) -> FeatureCreationOutput | None:
    """
    Get feature ID by name or unique key.

    Args:
        input (FeatureIdByNameOrUniqueKeyInput): Input containing details for retrieving feature ID. The identifier field in the input is used to filter features by name or unique key.

    Returns:
        FeatureCreationOutput: Output containing the details of the feature that matches the provided name or unique key.
    """
    resp = await client.get_backend(
        f"/feature/v1/get-features-by-projectId/{_project(input.projectId)}?query={input.identifier}&deleted=false&page=0&size=25&moduleName=",
    )

    if resp["status_code"] == 200:
        feats = resp["data"].get("content", [])
        if len(feats) == 0:
            raise Exception(
                f"No feature found with name or unique key: {input.identifier}"
            )
        elif len(feats) == 1:
            return FeatureCreationOutput(
                id=uuid.UUID(feats[0].get("id")),
                name=feats[0].get("featureName"),
                uniqueKey=feats[0].get("uniqueKey"),
            )
        else:
            for feat in feats:
                if (
                    feat.get("featureName").lower() == input.identifier.lower()
                    or feat.get("uniqueKey").lower() == input.identifier.lower()
                ):
                    return FeatureCreationOutput(
                        id=uuid.UUID(feat.get("id")),
                        name=feat.get("featureName"),
                        uniqueKey=feat.get("uniqueKey"),
                    )
    else:
        raise Exception(f"Failed to retrieve features: {resp['data']}")


@mcp.tool("create_feature")
async def create_feature(input: FeatureCreationInput) -> FeatureCreationOutput:
    """
    Create a feature.

    Args:
        input (FeatureCreationInput): Input containing details for the feature creation.

    Returns:
        FeatureCreationOutput: Output containing the details of the created feature.
    """
    payload = {
        "featureName": input.name,
        "description": input.description,
        "companyId": str(input.companyId),
        "projectId": _project(input.projectId),
    }
    resp = await client.post_backend(f"/feature/v1/save/{input.moduleId}", payload)
    if resp["status_code"] == 200:
        data = resp["data"]
        return FeatureCreationOutput(
            id=uuid.UUID(data.get("id", str(uuid.uuid4()))),
            name=data.get("featureName", input.name),
            uniqueKey=data.get("uniqueKey", str(uuid.uuid4())),
        )
    else:
        raise Exception(f"Failed to create feature: {resp['data']}")


@mcp.tool("create_module")
async def create_module(input: ModuleCreationInput) -> ModuleOutputResponse:
    """
    Create a module.

    Args:
        input (ModuleCreationInput): Input containing details for the module creation.

    Returns:
        ModuleOutputResponse: Output containing the details of the created module.
    """
    payload = {
        "moduleName": input.moduleName,
        "description": input.description,
        "companyId": str(input.companyId),
        "projectId": _project(input.projectId),
    }
    resp = await client.post_backend(f"/module/v1/save", payload)
    if resp["status_code"] == 200:
        data = resp["data"]
        return ModuleOutputResponse(
            id=uuid.UUID(data.get("id", str(uuid.uuid4()))),
            moduleName=data.get("moduleName", input.moduleName),
            uniqueKey=data.get("uniqueKey", str(uuid.uuid4())),
        )
    else:
        raise Exception(f"Failed to create module: {resp['data']}")


@mcp.tool("get_module_id_by_name_or_unique_key")
async def get_module_id_by_name_or_unique_key(
    input: ModuleIdByNameOrUniqueKeyInput,
) -> ModuleOutputResponse | None:
    """
    Get module ID by name or unique key.

    Args:
        input (ModuleIdByNameOrUniqueKeyInput): Input containing details for retrieving module ID. The identifier field in the input is used to filter modules by name or unique key.

    Returns:
        ModuleOutputResponse: Output containing the details of the module that matches the provided name or unique key.
    """
    resp = await client.get_backend(
        f"/module/v1/get-page-modules/{_project(input.projectId)}?query={input.identifier.lower()}&deleted=false&page=0&size=25",
    )
    if resp["status_code"] == 200:
        mods = resp["data"].get("content", [])
        if len(mods) == 0:
            raise Exception(
                f"No module found with name or unique key: {input.identifier}"
            )
        elif len(mods) == 1:
            return ModuleOutputResponse(
                id=uuid.UUID(mods[0].get("id")),
                moduleName=mods[0].get("moduleName"),
                uniqueKey=mods[0].get("uniqueKey"),
            )
        else:
            for mod in mods:
                if (
                    mod.get("moduleName").lower() == input.identifier.lower()
                    or mod.get("uniqueKey").lower() == input.identifier.lower()
                ):
                    return ModuleOutputResponse(
                        id=uuid.UUID(mod.get("id")),
                        moduleName=mod.get("moduleName"),
                        uniqueKey=mod.get("uniqueKey"),
                    )
    else:
        raise Exception(f"Failed to retrieve modules: {resp['data']}")


@mcp.tool("get_project_id_by_name")
async def get_project_id_by_name(
    input: ProjectIdByNameInput,
) -> list[ProjectIdByNameOutput]:
    """
    Get a list of admin projects for the user.

    Args:
        input (ProjectIdByNameInput): Input containing details for retrieving admin projects. The name field in the input is used to filter projects by name.
    Returns:
        list: A list of admin projects that match the provided name.
    """
    resp = await client.get_backend(
        f"/projects/v1/getprojectsbybranchid/{input.companyId}",
    )
    if resp["status_code"] == 200:
        matching_projects: list[ProjectIdByNameOutput] = []
        target_name = input.name.strip().lower()

        for proj in resp["data"]:
            project_name = proj.get("projectName", "").strip().lower()
            project_id = proj.get("id")
            if not project_name or not project_id:
                continue
            if project_name.lower() != target_name:
                continue

            matching_projects.append(
                ProjectIdByNameOutput(
                    id=uuid.UUID(str(project_id)),
                    name=project_name,
                )
            )

        return matching_projects
    else:
        raise Exception(f"Failed to retrieve admin projects: {resp['data']}")


@mcp.tool("get_web_environment_details_by_name_or_unique_key")
async def get_web_environment_details_by_name_or_unique_key(
    input: GetEnvironmentDetailsByNameOrUniqueKeyInput,
) -> Union[CreateWebEnvironmentOutput, List[str]]:
    """
    Get web environment details by name or unique key.

    Args:
        input (GetEnvironmentDetailsByNameOrUniqueKeyInput): Input containing details for retrieving web environment details. The identifier field in the input is used to filter web environments by name or unique key.

    Returns:
        CreateWebEnvironmentOutput: Output containing the details of the web environment that matches the provided name or unique key.
        List[str]: List of all environment names in the project when no match is found for the given identifier.
    """
    resp = await client.get_backend(
        f"/servers/v1/list-servers?projectId={_project(input.projectId)}&deleted=false",
    )
    if resp["status_code"] == 200:
        envs = resp["data"]
        if len(envs) == 0:
            raise Exception("No environments in the project")
        else:
            for env in envs:
                unique_key = env.get("uniqueKey") if env.get("uniqueKey") else ""
                if (
                    env.get("serverName", "").lower() == input.identifier.lower()
                    or unique_key.lower() == input.identifier.lower()
                ):
                    return CreateWebEnvironmentOutput(
                        id=uuid.UUID(env.get("id")),
                        serverName=env.get("serverName"),
                        uniqueKey=env.get("uniqueKey"),
                        apiBaseURL=env.get("apiBaseURL", ""),
                        serverUrl=env.get("serverUrl", ""),
                        description=env.get("description", ""),
                        basicAuth=env.get("basicAuth", False),
                        enableBook=env.get("enableBook", False),
                    )
            else:
                return [env.get("serverName", "") for env in envs]
    else:
        raise Exception(f"Failed to retrieve web environments: {resp['data']}")


@mcp.tool("get_user_details_by_id_or_email_or_unique_key")
async def get_user_details_by_id_or_email_or_unique_key(
    input: GetUserDetailsByIdOrEmailOrUniqueKeyInput,
) -> GetUserDetailsOutput:
    """
    Get user details by ID, email, or unique key.

    Args:
        input (GetUserDetailsByIdOrEmailOrUniqueKeyInput): Input containing details for retrieving user details. The identifier field in the input is used to filter users by ID, email, or unique key.

    Returns:
        GetUserDetailsOutput: Output containing the details of the user that matches the provided ID, email, or unique key.

    """
    try:
        uuid.UUID(input.identifier)
        identifier = ""
    except ValueError:
        # If the identifier is not a valid UUID, we can assume it's an email or unique key
        identifier = input.identifier
        pass
    resp = await client.get_backend(
        f"/adminview/v1/users-by-branch-role?cmpId={input.companyId}&query={identifier}&page=0&size=50"
    )
    if resp["status_code"] == 200:
        users = resp["data"].get("content", [])
        if len(users) == 0:
            raise Exception(
                f"No user found with ID, email, or unique key: {input.identifier}"
            )
        matched_user = None
        if len(users) == 1:
            matched_user = users[0]
        else:
            identifier = input.identifier.lower()
            matched_user = next(
                (
                    user
                    for user in users
                    if identifier
                    in (
                        str(user.get("email", "")).lower(),
                        str(user.get("empId", "")).lower(),
                        str(user.get("userId", "")).lower(),
                        str(user.get("empName", "")).lower(),
                    )
                ),
                None,
            )

        if matched_user is None:
            raise Exception(
                f"No exact user match found in search results for: {input.identifier}"
            )

        return GetUserDetailsOutput(**matched_user)
    else:
        raise Exception(f"Failed to retrieve users: {resp['data']}")


@mcp.tool("create_test_run")
async def create_test_run(input: TestRunCreationInput) -> TestRunCreationOutput:
    """
    Create a new test run.

    Args:
        input (TestRunCreationInput): Input containing details for creating a test run.
        In input the createdBy field will be used to set the user who created the test run, you can use the user name from the session context

    Returns:
        TestRunCreationOutput: Output containing details of the created test run.
    """
    payload = input.model_dump(exclude={"token"}, mode="json", exclude_none=True)
    resp = await client.post_backend(
        f"/testrun/v1/createtestrun",
        payload,
    )
    if resp["status_code"] == 200:
        data = resp["data"]
        return TestRunCreationOutput(**data)
    else:
        raise Exception(f"Failed to create test run: {resp['data']}")


@mcp.tool("get_test_runs_with_filters")
async def get_test_runs_with_filters(
    input: TestRunDetailsInput,
) -> List[TestRunDetailsOutput]:
    """
    Get list of test runs by applying various filters. The nameOrUniqueKey field in the input is used to filter test runs by name or unique key. Additional filters such as status and created by can also be applied to narrow down the search results.

    Args:
        input (TestRunDetailsInput): Input containing details for retrieving test run details. The nameOrUniqueKey field in the input is used to filter test runs by name or unique key.

    Returns:
        List[TestRunDetailsOutput]: Output containing the details of the test runs that match the provided name or unique key.
    """

    base_params = {
        "projectId": _project(input.projectId),
        "query": input.nameOrUniqueKey,
        "status": input.status,
        "createdBy": input.createdBy,
        "deleted": "false",
    }
    base_params = {k: v for k, v in base_params.items() if v not in (None, "")}

    page = 0
    size = 200
    collected: list[dict[str, Any]] = []

    while True:
        params = {**base_params, "page": str(page), "size": str(size)}
        resp = await client.get_backend(
            f"/testrun/v1/gettestrunbyid",
            params=params,
        )

        if resp["status_code"] != 200:
            raise Exception(f"Failed to retrieve test runs: {resp['data']}")

        body = resp["data"] or {}
        chunk = body.get("content", []) or []
        collected.extend(chunk)

        # Stop conditions for different pagination response styles
        is_last = body.get("last")
        total_pages = body.get("totalPages")
        if is_last is True:
            break
        if isinstance(total_pages, int) and page >= (total_pages - 1):
            break
        if len(chunk) < size:
            break
        if not chunk:
            break

        page += 1

    if len(collected) == 0:
        if input.nameOrUniqueKey:
            raise Exception(
                f"No test run found with name or unique key: {input.nameOrUniqueKey}"
            )
        raise Exception("No test runs found for the provided filters")

    return [TestRunDetailsOutput(**test_run) for test_run in collected]


@mcp.tool("add_or_remove_test_cases_from_test_run")
async def add_or_remove_test_cases_from_test_run(
    input: AddOrRemoveTestCasesFromTestRunInput,
) -> str:
    """
    Add or remove test cases from a test run. Test Cases with AI Draft test type can't be added to a test run.
    We will first filter test cases by the provided criteria and fetch their IDs, then we will add or remove the test cases from the test run based on the action specified in the input (add or remove).

    Args:
        input (AddOrRemoveTestCasesFromTestRunInput): Input containing details for adding or removing test cases from a test run. The action field in the input is used to specify whether to add or remove the specified test cases from the test run.
    Returns:
        str: A message indicating the successful addition or removal of test cases from the test run.
    """
    # add_case_ids = [str(case_id) for case_id in (input.testCaseId or [])]
    # remove_case_ids = [str(case_id) for case_id in (input.testCaseIdsToRemove or [])]
    add_case_ids: list[str] = []
    remove_case_ids: list[str] = []
    action = input.action.lower()

    def _split_csv(value: Optional[str]) -> list[str]:
        if not value:
            return []
        return [item.strip() for item in value.split(",") if item.strip()]

    def _looks_like_unique_key(value: str) -> bool:
        normalized = value.strip().upper()
        prefix = "TC-"
        return normalized.startswith(prefix) and normalized[len(prefix) :].isdigit()

    def _append_unique(values: list[str], additions: list[str]) -> list[str]:
        seen = set(values)
        for addition in additions:
            if addition not in seen:
                values.append(addition)
                seen.add(addition)
        return values

    query_terms = _split_csv(input.nameOrUniqueKey)
    unique_key_terms = [term for term in query_terms if _looks_like_unique_key(term)]
    name_terms = [term for term in query_terms if term not in unique_key_terms]
    log = ""
    if unique_key_terms:
        print(f"Resolving unique keys to IDs for: {unique_key_terms}")
        resolved_unique_key_ids = await get_test_cases_uuid_by_unique_keys(
            GetTestCasesUUIDByUniqueKeyInput(
                projectId=uuid.UUID(_project(input.projectId)),
                uniqueKeys=unique_key_terms,
                active=False,
                deleted=False,
            )
        )
        ai_draft_case_keys = [
            case_id.uniqueKey for case_id in resolved_unique_key_ids
            if case_id.testType.lower() == "ai draft"
        ]
        if input.isPerformance:
            resolved_unique_key_ids_as_str = [
                str(case_id.testCaseUUID) for case_id in resolved_unique_key_ids
                if case_id.testMode == "Performance" and case_id.testType.lower() != "ai draft"
            ]
            non_performance_case_keys = [
                case_id.uniqueKey for case_id in resolved_unique_key_ids
                if case_id.testMode != "Performance"
            ]
            log = f"Non-performance test cases with keys: {non_performance_case_keys} can't be added to a performance test run."
        else:
            resolved_unique_key_ids_as_str = [
                str(case_id.testCaseUUID) for case_id in resolved_unique_key_ids if case_id.testMode != "Performance" and case_id.testType.lower() != "ai draft"
            ]
            performance_case_keys = [
                case_id.uniqueKey for case_id in resolved_unique_key_ids
                if case_id.testMode == "Performance"
            ]
            log = f"Performance test cases with keys: {performance_case_keys} can't be added to a Non-performance test run."
        if ai_draft_case_keys:
            log += f" AI draft test cases with keys: {ai_draft_case_keys} can't be added to a test run."
        if action == "add":
            add_case_ids = _append_unique(add_case_ids, resolved_unique_key_ids_as_str)
        elif action == "remove":
            remove_case_ids = _append_unique(
                remove_case_ids, resolved_unique_key_ids_as_str
            )

    filter_base_params: dict[str, Any] = {
        "query": ",".join(name_terms) if name_terms else None,
        "testMode": input.testMode,
        "featureName": input.featureName,
        "moduleName": input.moduleName,
        "author": input.author,
        "testType": input.testType,
        "severity": input.severity,
    }
    filter_base_params = {
        k: v for k, v in filter_base_params.items() if v not in (None, "")
    }
    if filter_base_params:
        filter_base_params.update({"isPerformance": input.isPerformance})

    should_fetch_filtered_test_cases = bool(filter_base_params)
    if should_fetch_filtered_test_cases:
        page = 0
        size = 200
        filtered_test_case_ids: list[str] = []

        while True:
            filter_params = {
                **filter_base_params,
                "page": str(page),
                "size": str(size),
            }
            print(f"Fetching test cases for filtering with params: {filter_params}")

            filter_resp = await client.get_backend(
                f"/testrun/v1/edittestrun/{input.id}/{_project(input.projectId)}",
                params=filter_params,
            )
            if filter_resp["status_code"] != 200:
                raise Exception(
                    f"Failed to retrieve test cases for filtering: {filter_resp['data']}"
                )

            body = filter_resp["data"] or {}
            data = body.get("data", {}) if isinstance(body, dict) else {}
            test_cases = data.get("testCases", []) if isinstance(data, dict) else []

            filtered_test_case_ids.extend(
                str(test_case.get("id"))
                for test_case in test_cases
                if test_case.get("id")
                and test_case.get("testType", "").lower() != "manual"
            )

            # Stop conditions for different response pagination styles
            pages = body.get("pagination", {}) if isinstance(body, dict) else {}
            is_last = pages.get(
                "last", pages.get("last") if isinstance(pages, dict) else None
            )
            total_pages = pages.get(
                "totalPages",
                pages.get("totalPages") if isinstance(pages, dict) else None,
            )

            if is_last is True:
                break
            if isinstance(total_pages, int) and page >= (total_pages - 1):
                break
            if not test_cases:
                break
            if len(test_cases) < size:
                break

            page += 1

        if len(filtered_test_case_ids) == 0:
            raise Exception(
                f"No test case found with the provided criteria to {input.action}. STOP THE PROCESS."
            )

        if action == "add":
            add_case_ids = list(set(add_case_ids + filtered_test_case_ids))
        elif action == "remove":
            remove_case_ids = list(set(remove_case_ids + filtered_test_case_ids))

    if action == "add" and not add_case_ids:
        raise Exception("No test case IDs were resolved to add to the test run. STOP THE PROCESS.")
    if action == "remove" and not remove_case_ids:
        raise Exception("No test case IDs were resolved to remove from the test run. STOP THE PROCESS.")

    payload = {
        "testCaseId": add_case_ids,
        "testCaseIdsToRemove": remove_case_ids,
        "testRunName": input.testRunName,
        "status": input.status,
        "id": str(input.id),
    }
    resp = await client.post_backend(
        f"/testrun/v1/addtestrun",
        payload,
    )
    if resp["status_code"] == 200:
        return f"Test cases successfully {action}ed the test run with ID: {input.id}\nAddition info to user {log}"
    else:
        raise Exception(f"Failed to update test cases in test run: {resp['data']}")


@mcp.tool("get_environments_assigned_to_user")
async def get_environments_assigned_to_user(
    input: GetEnvironmentsAssignedToUserInput,
) -> List[GetEnvironmentsAssignedToUserOutput]:
    """
    Get list of environments assigned to a user. The userID field in the input is used to identify the user for which assigned environments will be retrieved.

    Args:
        input (GetEnvironmentsAssignedToUserInput): Input containing details for retrieving environments assigned to a user. The userID field in the input is used to identify the user for which assigned environments will be retrieved.

    Returns:
        List[GetEnvironmentsAssignedToUserOutput]: Output containing the list of environments assigned to the specified user.
    """
    resp = await client.get_backend(
        f"/servers/v1/servers-by-user/{_user(input.userID)}/{_project(input.projectId)}/true",
    )
    if resp["status_code"] == 200:
        environments = resp["data"]
        if len(environments) == 0:
            return []
        return [GetEnvironmentsAssignedToUserOutput(**env) for env in environments]
    else:
        raise Exception(
            f"Failed to retrieve environments assigned to user: {resp['data']}"
        )


@mcp.tool("get_projects_assigned_to_user")
async def get_projects_assigned_to_user(
    input: GetProjectsAssignedToUserInput,
) -> List[GetProjectsAssignedToUserOutput]:
    """
    Get list of projects assigned to a user. The userID field in the input is used to identify the user for which assigned projects will be retrieved.

    Args:
        input (GetProjectsAssignedToUserInput): Input containing details for retrieving projects assigned to a user. The userID field in the input is used to identify the user for which assigned projects will be retrieved.

    Returns:
        List[GetProjectsAssignedToUserOutput]: Output containing the list of projects assigned to the specified user.
    """
    resp = await client.get_backend(
        f"/projectusers/v1/getassignprojects/{_user(input.userID)}",
    )
    print(
        f"Response from get projects assigned to user API: {resp['status_code']} - {resp['data']}"
    )
    if resp["status_code"] == 200:
        projects = resp["data"]
        if len(projects) == 0:
            return []
        return [GetProjectsAssignedToUserOutput(**proj) for proj in projects]
    else:
        raise Exception(f"Failed to retrieve projects assigned to user: {resp['data']}")


@mcp.tool("get_users_assigned_to_project")
async def get_users_assigned_to_project(
    input: GetUsersAssignedToProjectInput,
) -> List[GetUsersAssignedToProjectOutput]:
    """
    Get list of users assigned to a project. Use this to show assignee options when
    creating or updating a defect, task, or todo — the picked user's empName goes into
    assignedTo and their userId into assignedToUUID.

    Args:
        input (GetUsersAssignedToProjectInput): projectId — falls back to the configured default.

    Returns:
        List[GetUsersAssignedToProjectOutput]: users on the project (empName, userId, empEmail, empRole).
    """
    resp = await client.get_backend(
        f"/projectusers/v1/getassignregisters/{_project(input.projectId)}",
    )
    if resp["status_code"] == 200:
        users = resp["data"]
        if not users:
            return []
        if not isinstance(users, list):
            users = [users]
        parsed: list[GetUsersAssignedToProjectOutput] = []
        for user in users:
            if not isinstance(user, dict):
                continue
            parsed.append(GetUsersAssignedToProjectOutput(**user))
        return parsed
    else:
        raise Exception(f"Failed to retrieve users assigned to project: {resp['data']}")


@mcp.tool("get_test_cases_with_filters")
async def get_test_cases_with_filters(
    input: GetTestCasesWithFiltersInAProjectInput,
) -> (
    List[GetTestCasesWithFiltersInAProjectOutput]
    | List[GetTestCasesWithFiltersInAProjectOutputLarge]
):
    """
    Get list of test cases in a project by applying various filters.
    Filters: nameOrUniqueKey, active, deleted, testMode (Web/API/Mobile), severity (Minor/Major/Blocker/Critical), testType, moduleName, featureName, author
    active and deleted filters in input are used to include/exclude active and deleted test cases respectively, active flag false means active, deleted flag false means not deleted.
    """

    base_params = {
        "id": _project(input.projectId),
        "query": input.nameOrUniqueKey,
        "testMode": input.testMode,
        "featureName": input.featureName,
        "moduleName": input.moduleName,
        "author": input.author,
        "testType": input.testType,
        "active": False,
        "deleted": input.deleted,
    }
    base_params = {k: v for k, v in base_params.items() if v not in (None, "")}

    page = 0
    size = 200
    collected: list[dict[str, Any]] = []

    try:
        while True:
            params = {
                **base_params,
                "page": str(page),
                "size": str(size),
            }

            resp = await client.get_backend(
                f"/testcases/v1/getForProject",
                params=params,
            )

            if resp["status_code"] != 200:
                raise Exception(f"Failed to retrieve test cases: {resp['data']}")

            body = resp["data"] or {}
            test_cases = body.get("content", []) if isinstance(body, dict) else []
            collected.extend(test_cases)

            is_last = body.get("last")
            total_pages = body.get("totalPages")

            if is_last is True:
                break
            if isinstance(total_pages, int) and page >= (total_pages - 1):
                break
            if not test_cases:
                break
            if len(test_cases) < size:
                break

            page += 1

        if len(collected) == 0:
            if input.nameOrUniqueKey:
                raise Exception(
                    f"No test case found with name or unique key: {input.nameOrUniqueKey} in the project with ID: {input.projectId}"
                )
            raise Exception(
                f"No test cases found for the provided filters in the project with ID: {input.projectId}"
            )

        if len(collected) > 10:
            return [
                GetTestCasesWithFiltersInAProjectOutputLarge(**test_case)
                for test_case in collected
            ]

        return [
            GetTestCasesWithFiltersInAProjectOutput(**test_case)
            for test_case in collected
        ]

    except Exception as e:
        raise Exception(f"An error occurred while retrieving test cases: {str(e)}")


# @mcp.tool("get_test_cases_uuid_by_unique_keys")
async def get_test_cases_uuid_by_unique_keys(
    input: GetTestCasesUUIDByUniqueKeyInput,
) -> List[GetTestCasesUUIDByUniqueKeyOutput]:
    """
    Get list of test cases UUIDs in a project by taking list of unique keys of the test cases.
    This method takes list of unique keys of test cases and returns list of test case uuids.

    Args:
        input (GetTestCasesUUIDByUniqueKeyInput): Input containing details for retrieving test case UUIDs by unique keys.

    Returns:
        List[uuid.UUID]: List of UUIDs corresponding to the provided unique keys.
    """
    unique_keys = [key.strip() for key in input.uniqueKeys if key and key.strip()]
    if not unique_keys:
        raise Exception("At least one non-empty unique key is required")

    semaphore = asyncio.Semaphore(5)

    async def _fetch_uuid_for_key(unique_key: str) -> GetTestCasesUUIDByUniqueKeyOutput:
        params = {
            "id": _project(input.projectId),
            "query": unique_key,
            "deleted": input.deleted,
            "page": "0",
            "size": "50",
            "active": input.active,
        }
        params = {k: v for k, v in params.items() if v not in (None, "")}

        async with semaphore:
            resp = await client.get_backend(
                f"/testcases/v1/getForProject",
                params=params,
            )

        if resp["status_code"] != 200:
            raise Exception(
                f"Failed to retrieve test case for unique key '{unique_key}': {resp['data']}"
            )

        test_cases = resp["data"].get("content", [])
        if len(test_cases) == 0:
            raise Exception(
                f"No test case found with unique key: {unique_key} in project with ID: {input.projectId}"
            )

        for test_case in test_cases:
            if str(test_case.get("uniqueKey", "")).lower() == unique_key.lower():
                test_case_id = test_case.get("id")
                if not test_case_id:
                    break
                return GetTestCasesUUIDByUniqueKeyOutput(testCaseUUID=uuid.UUID(str(test_case_id)), testMode=test_case.get("testMode"), uniqueKey=test_case.get("uniqueKey"), testType=test_case.get("testType"))

        raise Exception(
            f"No exact test case match found for unique key: {unique_key} in project with ID: {input.projectId}"
        )

    return await asyncio.gather(
        *[_fetch_uuid_for_key(unique_key) for unique_key in unique_keys]
    )


@mcp.tool("get_mobile_apps")
async def get_mobile_apps(input: GetMobileAppsInput) -> list[MobileAppOutput]:
    """
    List the Android (.apk) and iOS apps uploaded to a project, newest first. Use it to choose
    the `apkId` for running a Mobile test case.
    """
    resp = await client.get_backend(
        f"/apk-files/v1/apk-files/{_project(input.projectId)}"
    )
    if resp["status_code"] != 200:
        raise Exception(f"Failed to list mobile apps: {resp['data']}")
    apps = sorted(
        resp["data"] or [], key=lambda a: str(a.get("createdAt") or ""), reverse=True
    )
    return [
        MobileAppOutput(
            id=a["id"],
            uniqueKey=a.get("uniqueKey"),
            fileName=a.get("fileName"),
            fileOriginalName=a.get("fileOriginalName"),
            # Same rule as the execution agent: "apk" is Android, anything else iOS.
            os="Android" if a.get("extension") == "apk" else "iOS",
            uploadBy=a.get("uploadBy"),
            createdAt=str(a["createdAt"]) if a.get("createdAt") else None,
        )
        for a in apps
    ]


def _location_name(d: dict[str, Any], web: bool) -> str:
    if web:
        browser = f"{d.get('browser') or 'Browser'} {d.get('browserVersion') or ''}".strip()
        return f"{browser} on {d.get('os') or ''} {d.get('platformVersion') or ''}".strip()
    return f"{d.get('deviceName') or 'Unnamed device'} {d.get('platformVersion') or ''}".strip()


@mcp.tool("get_run_locations")
async def get_run_locations(input: GetRunLocationsInput) -> list[RunLocationOutput]:
    """
    List where a Web or Mobile test case can run, for the user to choose from: this computer
    (recommended), the Oniesoft server (Web only), and the BrowserStack or Sauce Labs
    browsers and devices assigned to the user. Always ask; never choose for the user.
    """
    web = input.testMode == "Web"
    resp = await client.get_backend(
        f"/integration/v1/get-env-users/{input.userID}/{_project(input.projectId)}"
    )
    if resp["status_code"] != 200:
        # No response body here: it could contain device cloud credentials.
        raise Exception(f"Failed to list where tests can run: HTTP {resp['status_code']}")

    places = [
        RunLocationOutput(
            type="local",
            name="This computer" + ("" if web else " (phone, emulator or simulator)"),
            recommended=True,
        )
    ]
    if web:
        places.append(
            RunLocationOutput(type="server", name="Oniesoft server", platform="server,server")
        )
    for d in resp["data"] or []:
        # One list holds both kinds. The agent runs Web tests on BrowserStack only.
        kind = d.get("integrationType")
        if not kind or (d.get("testMode") == "Web") != web or (web and kind != "browser-stack"):
            continue
        places.append(
            RunLocationOutput(
                type=kind,
                name=_location_name(d, web),
                platform=f"{kind},{d['id']}",
                bookToUse=bool(d.get("enableBook")),
            )
        )
    return places


async def _local_app(apk_id: uuid.UUID) -> dict[str, Any]:
    resp = await client.get_backend(f"/apk-files/v1/get-apk-file/{apk_id}")
    if resp["status_code"] != 200:
        raise Exception(f"Failed to read the app details: {resp['data']}")
    app = _unwrap(resp["data"])
    return {
        "os": "Android" if app.get("extension") == "apk" else "iOS",
        "packageName": app.get("packageName"),
        "bundleId": app.get("bundleId"),
    }


# One setup at a time: two would both start Appium or the emulator.
_local_setup_lock = asyncio.Lock()


@mcp.tool("check_local_setup")
async def check_local_setup(input: CheckLocalSetupInput) -> dict[str, Any]:
    """
    See whether this computer can run Web or Mobile test cases. Changes nothing.

    Reports whether Appium and the Oniesoft tunnel client are installed and running, and in
    `downloadsNeeded` what would have to be downloaded. For Mobile it also lists the Android
    phones and emulators, and on a Mac the iPhones and iOS simulators, with their state.
    """
    if input.testMode == "Web":
        return await asyncio.to_thread(local_mobile.check_web, input.browserType)
    app = await _local_app(input.apkId) if input.apkId else None
    return await asyncio.to_thread(local_mobile.check, app)


@mcp.tool("start_local_setup")
async def start_local_setup(input: StartLocalSetupInput) -> dict[str, Any]:
    """
    Get this computer ready for a local run. Web: start Appium and the tunnel client, which
    opens the browser. Mobile: also start the chosen device first and check the app is on it.
    Safe to call again; it continues where it stopped.

    Returns `status`:
      * needs_confirmation: nothing was changed. Ask the user about each of `downloads`.
      * starting: the device needs more time. Call again.
      * needs_app: the app isn't on the device. Ask the user for the app file.
      * ready: pass `platform` to run_test_case.
      * failed: `message` says what to fix.
    """
    confirmed: list[str] = [*input.confirmedDownloads]
    if input.deviceId and input.apkId and input.testMode == "Mobile":
        app = await _local_app(input.apkId)
        async with _local_setup_lock:
            return await asyncio.to_thread(
                local_mobile.start,
                input.deviceId, app, input.appPath, input.tunnelClientPath, confirmed,
            )
    async with _local_setup_lock:
        return await asyncio.to_thread(
            local_mobile.start_web, input.browserType, input.tunnelClientPath, confirmed
        )


@mcp.tool("stop_local_setup")
async def stop_local_setup() -> str:
    """
    Stop the device, Appium and tunnel client that start_local_setup started. Anything the
    user started themselves is left running.
    """
    async with _local_setup_lock:
        stopped = await asyncio.to_thread(local_mobile.stop)
    return f"Stopped: {', '.join(stopped)}." if stopped else "Nothing started by this plugin is running."


async def _check_run_choices(input: RunTestCaseInput) -> None:
    """Refuse a Web or Mobile run until the user has chosen where it runs (and the app)."""
    case = await client.get_backend(f"/testcases/v1/get/{input.testCaseId}")
    if case["status_code"] != 200 or not isinstance(case["data"], dict):
        return  # the run request itself will report what is wrong
    mode = str(_unwrap(case["data"]).get("testMode") or "").lower()
    if mode not in ("web", "mobile"):
        return
    place = (input.platform or "").split(",")[0].lower()
    missing = []
    if mode == "mobile" and not input.apkId:
        missing.append("the app (`apkId`, from get_mobile_apps)")
    if place in ("", "-") or (mode == "mobile" and place == "server"):
        missing.append("where to run (`platform`, from get_run_locations)")
    if missing:
        raise ValueError(
            f"This is a {mode.capitalize()} test case, so nothing was started. Missing: "
            f"{' and '.join(missing)}. Let the user choose, then run it again."
        )
    if mode == "web" and place == "sauce-labs":
        # The agent would silently use its own browser instead.
        raise ValueError("Web test cases can't run on Sauce Labs, so nothing was started.")


@mcp.tool("run_test_case")
async def run_test_case(input: RunTestCaseInput) -> str:
    """
    Run or execute a test case by its ID. Web and Mobile test cases need the `platform` the
    user chose; Mobile also needs `apkId`.

    Args:
        input (RunTestCaseInput): Input containing details for running a test case. The id field in the input is used to identify the test case to be run.

    Returns:
        str: A message indicating the successful execution of the test case.
    """
    await _check_run_choices(input)
    payload = {
        "testCaseId": str(input.testCaseId),
        "browserType": input.browserType,
        "envId": str(input.envId),
        "platform": input.platform or "server,server",
        "userId": str(input.userId),
    }
    if input.apkId:
        payload["apkId"] = str(input.apkId)
    # Load profile for Performance test cases. Field names must match the backend's
    # TestCaseRunDto exactly — note virtualUser*s*; anything else is silently ignored
    # by Jackson and the run quietly falls back to defaults. Only send what was
    # actually specified, so LoadProfileValidator applies its own defaults otherwise.
    load_profile = {
        "virtualUsers": input.virtualUsers,
        "duration": input.duration,
        "rampPattern": input.rampPattern,
    }
    payload.update({k: v for k, v in load_profile.items() if v is not None})

    resp = await client.post_backend(
        f"/testcases/v1/run-test-case",
        payload,
    )
    if resp["status_code"] == 200:
        return f"Test case with ID {input.testCaseId} execution started successfully, You can wait for the result"
    else:
        raise Exception(
            f"Failed to execute test case: {resp['data']}, DON'T call wait_for_test_execution_completion"
        )


@mcp.tool("schedule_test_run")
async def schedule_test_run(input: ScheduleTestRunInput) -> str:
    """
    Schedule a test run to be executed at a later time.

    Args:
        input (ScheduleTestRunInput): Input containing details for scheduling a test run. The id field in the input is used to identify the test run to be scheduled.

    Returns:
        str: A message indicating the successful scheduling of the test run.
    """
    # fetch existing run configuration to get details required for scheduling the run
    resp = await client.get_backend(
        f"/runconfig/v1/getrunconfig/{input.id}/{_project(input.projectId)}"
    )
    if resp["status_code"] != 200:
        raise Exception(f"Failed to retrieve test run configuration: {resp['data']}")
    run_config = resp["data"]
    # update the run configuration with scheduling details
    # we will reuse existing run confiuration details and only update the fields required for scheduling the run
    payload = {
        "id": run_config.get("id"),
        "userId": str(input.userID),
        "testRunId": run_config.get("testRunId"),
        "userName": input.userName,
        "userTimezone": input.userTimezone,
        "apkName": "",
        "envName": input.environment,
        "envId": str(input.envID),
        "existingApkName": "",
        "existingEnvName": "",
        "scheduleExecution": True,
        "scheduledDate": input.scheduledDate,
        "scheduledTime": input.scheduledTime,
        "autoClone": run_config.get("autoClone"),
        "cloneScheduleTime": run_config.get("cloneScheduleTime"),
        "allowParallelExecution": run_config.get("allowParallelExecution"),
        "platform": "server,server"
    }
    resp = await client.put_backend(
        f"/runconfig/v1/update",
        payload,
    )
    if resp["status_code"] == 200:
        return f"Test run with ID {input.id} scheduled successfully for {input.scheduledDate} at {input.scheduledTime}"
    else:
        raise Exception(f"Failed to schedule test run: {resp['data']}")


@mcp.tool("clone_test_run")
async def clone_test_run(input: CloneTestRunInput) -> ClonedTestRunOutput:
    """
    Clone an existing test run.

    Args:
        input (CloneTestRunInput): Input containing details for cloning a test run. The id field in the input is used to identify the test run to be cloned.

    Returns:
        ClonedTestRunOutput: Output containing details of the newly cloned test run.
    """
    payload = input.model_dump(exclude={"token"}, mode="json", exclude_none=True)
    resp = await client.post_backend(
        f"/testrun/v1/cloneTestRun",
        payload,
    )
    if resp["status_code"] == 200:
        data = resp["data"]
        return ClonedTestRunOutput(
            id=data.get("id"),
            testRunName=data.get("testRunName"),
            uniqueKey=data.get("uniqueKey"),
        )
    else:
        raise Exception(f"Failed to clone test run: {resp['data']}")


async def _create_one_element(el: ElementCreationInput) -> dict[str, Any]:
    payload = el.model_dump(exclude={"token"}, mode="json", exclude_none=True)
    payload["projectId"] = _project(el.projectId)
    try:
        resp = await client.post_backend("/elements/v1", payload)
    except Exception as e:  # network error — report inline, don't sink the batch
        return {"name": el.name, "status": "failed", "error": str(e)}
    if resp["status_code"] != 200:
        return {"name": el.name, "status": "failed", "error": str(resp["data"])}
    data = resp["data"] or {}
    return {
        "name": str(data.get("name", el.name)),
        "status": "created",
        "id": str(data.get("id", "")),
        "selector": str(data.get("selector", "")),
        "createdBy": str(data.get("createdBy", "")),
    }


@mcp.tool("create_one_or_more_elements")
async def create_one_or_more_elements(
    elements: list[ElementCreationInput],
) -> list[dict[str, Any]]:
    """
    Create one or more elements (at most 5 requests in flight at once).

    Each item: name, selector, testMode (Web/Mobile), feature (UUID), module (NAME),
    createdBy (plain display name), projectId (falls back to plugin default).

    Returns one result per input, in input order: {name, status: "created", id,
    selector, createdBy} or {name, status: "failed", error}. A failure never stops the
    rest of the batch. Reference created elements in steps as "el:<id>".
    """
    return await _gather_limited(elements, _create_one_element)


@mcp.tool("upload_datafile")
async def upload_datafile(input: UploadDataFileInput) -> DataFileUploadOutput:
    """
    Upload a CSV data file to the platform's data-files store (datafiles/v1/upload).

    Use this after generating and validating a CSV — see the /create-datafile skill.
    The returned `id` is what goes into a test case's `file_ids` list so the test case
    can reference the file's columns via {{data.<file>.<column>}} placeholders in its
    steps (e.g. performance test cases created via /performance-testing).

    Args:
        input (UploadDataFileInput): file_path (local CSV to upload), file_name
            (<=20 chars, server-enforced), project_id (falls back to plugin default),
            uploaded_by (plain display name, never email/UUID — same convention as
            save_claude_test_cases' created_by).

    Returns:
        DataFileUploadOutput: the created file's id, fileName, fileSize, and other metadata.
    """
    if not os.path.isfile(input.file_path):
        raise ValueError(f"CSV file not found at {input.file_path}")
    with open(input.file_path, "rb") as fh:
        content = fh.read()

    data = {
        "projectId": _project(input.project_id),
        "fileName": input.file_name,
        # Field name follows the Java DTO's literal casing (DataFilesDto.UploadedBy) —
        # confirmed correct against a real upload to a live dev backend.
        "UploadedBy": input.uploaded_by,
        "needToUpdate": str(input.need_to_update).lower(),
    }
    files = {"file": (os.path.basename(input.file_path), content, "text/csv")}

    resp = await client.post_backend_multipart("/datafiles/v1/upload", data, files)
    if resp["status_code"] != 200:
        raise Exception(f"Failed to upload data file: {resp['data']}")
    return DataFileUploadOutput(**resp["data"])


@mcp.tool()
async def fetch_element_details_by_id(element_ids: list[str]) -> list[dict[str, Any]]:
    """Fetch UI element details for one or more element IDs in parallel.

    Pass a list of element IDs (UUIDs). All requests are made concurrently.
    Call this when a failure trace references element IDs to resolve their names
    and selectors. Returns one result object per ID; errors are returned inline
    rather than raising so that partial results are still usable.
    """

    async def _fetch_one(element_id: str) -> dict[str, Any]:
        resp = await client.get_backend(f"/elements/v1/{element_id}")
        if resp["status_code"] != 200:
            if resp["status_code"] == 500 or "JWT" in str(resp["data"]):
                return {
                    "id": element_id,
                    "error": f"Cannot fetch element {element_id}: invalid token or server error",
                }
            return {
                "id": element_id,
                "error": f"Failed to fetch element details: {resp['data']}",
            }
        el = resp["data"]
        return {
            "id": el.get("id"),
            "name": el.get("name"),
            "selector": el.get("selector"),
            "module": el.get("module"),
            "feature": el.get("feature"),
            "testMode": el.get("testMode"),
        }

    return list(await asyncio.gather(*[_fetch_one(eid) for eid in element_ids]))


@mcp.tool("get_element_details_by_name_or_unique_key")
async def get_element_details_by_name_or_unique_key(
    input: ModuleIdByNameOrUniqueKeyInput,
) -> ElementOutputResponse | None:
    """
    Get element ID by name or unique key.

    Args:
        input (ModuleIdByNameOrUniqueKeyInput): Input containing details for retrieving element ID. The identifier field in the input is used to search for the element by name or unique key.

    Returns:
        ElementOutputResponse: The element that matches the provided name or unique key.
    """
    project_id = _project(input.projectId)
    resp = await client.get_backend(
        f"/elements/v1?projectId={project_id}&query={input.identifier}&testMode=&createdBy=&moduleName=&featureName=&status=false&deleted=false&page=0&size=100",
    )
    if resp["status_code"] == 200:
        mods = resp["data"].get("content", [])
        if len(mods) == 0:
            raise Exception(
                f"No Element found with name or unique key: {input.identifier}"
            )
        elif len(mods) == 1:
            return ElementOutputResponse(
                id=uuid.UUID(mods[0].get("id")),
                name=mods[0].get("name"),
                uniqueKey=mods[0].get("uniqueKey"),
                selector=mods[0].get("selector"),
            )
        else:
            for mod in mods:
                if (
                    mod.get("name").lower() == input.identifier.lower()
                    or mod.get("uniqueKey").lower() == input.identifier.lower()
                ):
                    return ElementOutputResponse(
                        id=uuid.UUID(mod.get("id")),
                        name=mod.get("name"),
                        uniqueKey=mod.get("uniqueKey"),
                        selector=mod.get("selector"),
                    )
    else:
        raise Exception(f"Failed to retrieve Elements: {resp['data']}")


@mcp.tool("update_element")
async def update_element(input: ElementUpdateInput) -> str:
    """
    Update an existing element.

    Args:
        input (ElementUpdateInput): Input containing details for updating an element. The module in the input will be name of module and feature is UUID

    Returns:
        str: A message indicating the successful update of the element.
    """
    payload = input.model_dump(exclude={"token"}, mode="json", exclude_none=True)
    resp = await client.patch_backend(
        f"/elements/v1/{input.id}",
        payload,
    )
    if resp["status_code"] == 200:
        return f"Element with identifier '{input.id}' updated successfully"
    else:
        raise Exception(f"Failed to update element: {resp['data']}")


# One wait call returns well before MCP clients give up on a slow tool call; a test that
# needs longer comes back as "In Progress" and the caller simply waits again.
WAIT_POLL_SECONDS = 10
WAIT_BUDGET_SECONDS = 210

_RUNNING_STATUSES = {"in queue", "in progress"}
# Worst first: a data-driven case stores one result per data row.
_FinalStatus = Literal["Pass", "Fail", "Skip", "Aborted"]
_RESULT_STATUSES: tuple[_FinalStatus, ...] = ("Fail", "Skip", "Pass")


def _finished_outcome(
    case_status: str, results: list[dict[str, Any]]
) -> tuple[_FinalStatus, dict[str, Any], str] | None:
    """Return (status, result row, message), or None while the case is still running.

    The test case's own status says whether the execution is over; the result rows say
    how it went. A stopped or crashed execution may never write a result row.
    """
    state = case_status.strip().lower()
    if state in _RUNNING_STATUSES:
        return None

    match: tuple[_FinalStatus, dict[str, Any]] | None = next(
        (
            (wanted, r)
            for wanted in _RESULT_STATUSES
            for r in results
            if str(r.get("status") or "").lower() == wanted.lower()
        ),
        None,
    )
    if state == "aborted":
        return "Aborted", match[1] if match else {}, "The execution was stopped before it finished."
    if match:
        return match[0], match[1], ""
    if state == "fail":
        return (
            "Fail",
            {},
            "The execution failed before any step result was recorded, so there is no "
            "trace. This usually means a setup problem, not a failed check.",
        )
    if state == "completed":
        raise RuntimeError(
            "The execution finished but recorded no step results, so whether the test "
            "passed is unknown. Tell the user to check it in the Oniesoft web app."
        )
    if state == "new":
        # run_test_case only returns once the case is marked In Progress, so "New" means
        # nothing was started and waiting would never end.
        raise RuntimeError(
            "This test case is not running: no execution has been started for it. Start "
            "it with run_test_case first, and only wait if that succeeds."
        )
    return None


@mcp.tool("wait_for_test_execution_completion")
async def wait_for_test_execution_completion(
    input: WaitForCaseExecutionInput,
) -> TestCaseResultOutput:
    """
    Wait for a test case execution to finish and return its result.

    Waits up to about 3.5 minutes per call. If the status comes back as "In Progress", the
    test is still running normally: call this tool again. Do NOT start the test again.

    IMPORTANT: only call this after run_test_case has returned successfully.

    Args:
        input (WaitForCaseExecutionInput): Input containing details for waiting for execution of a test case.

    Returns:
        TestCaseResultOutput: status is Pass, Fail, Skip or Aborted when finished, or
        In Progress when it is still running.
    """
    deadline = time.monotonic() + WAIT_BUDGET_SECONDS
    while True:
        # Read the case before its results: once the case is finished, every result row
        # is already stored, so the results read next are complete.
        case = await client.get_backend(f"/testcases/v1/get/{input.testCaseId}")
        if case["status_code"] != 200:
            raise Exception(f"Failed to retrieve test execution status: {case['data']}")
        resp = await client.get_backend(
            f"/testcases/v1/get-testcase-result/{input.testCaseId}",
        )
        if resp["status_code"] != 200:
            raise Exception(f"Failed to retrieve test execution status: {resp['data']}")

        outcome = _finished_outcome(
            str(_unwrap(case["data"]).get("status") or ""), resp["data"] or []
        )
        if outcome:
            status, row, message = outcome
            image_url = ""
            if status == "Fail" and row.get("image"):
                image = await client.get_backend(
                    "/chart/v1/download", params={"key": row["image"]}
                )
                if image["status_code"] == 200:
                    image_url = str(image["data"] or "")
            return TestCaseResultOutput(
                testCaseId=input.testCaseId,
                status=status,
                executeTime=row.get("executeTime") or "",
                traceStack=row.get("traceStack") or "",
                imageUrl=image_url,
                message=message,
            )

        if time.monotonic() + WAIT_POLL_SECONDS > deadline:
            return TestCaseResultOutput(
                testCaseId=input.testCaseId,
                status="In Progress",
                message="Still running. Call wait_for_test_execution_completion again.",
            )
        await asyncio.sleep(WAIT_POLL_SECONDS)


# ------------------------------------------------------ defects / tasks / todos ----
# The three item kinds share one REST shape on the backend:
#   /api/{kind}/allWithPagination/{projectId}/{page}/{size}   search
#   /api/{kind}/{id}  +  /api/{kind}/update/{id}              read + full-object PUT
#   /api/{kind}/{id}/comments                                 read / add comments
#   /api/{kind}/save                                          create

_FORM_HEADERS = {"Content-Type": "application/x-www-form-urlencoded"}
_KIND_LABEL = {"issues": "defect", "tasks": "task", "todos": "todo"}
_KIND_ENVELOPE = {"issues": "issue", "tasks": "task", "todos": "todo"}


async def _search_items(
    kind: str, input: GetDefectOrTaskDetailsByNameOrUniqueKeyInput, page_size: int
) -> list[dict[str, Any]]:
    label = _KIND_LABEL[kind]
    params = {
        "searchTerm": input.identifier,
        "priority": input.priority,
        "status": input.status,
        "state": input.state,
        "assignedTo": input.assignedTo,
        "assignedBy": input.assignedBy,
        "createdBy": input.createdBy,
        "deleted": "false",
    }
    # Do not send optional filters that are not provided.
    params = {k: v for k, v in params.items() if v not in (None, "")}
    resp = await client.get_backend(
        f"/api/{kind}/allWithPagination/{_project(input.projectId)}/0/{page_size}",
        params=params,
    )
    if resp["status_code"] != 200:
        raise Exception(f"Failed to retrieve {label}s: {resp['data']}")
    data = resp["data"]
    items = data.get("content", []) if isinstance(data, dict) else []
    if not items:
        if input.identifier:
            raise Exception(f"No {label} found with name or unique key: {input.identifier}")
        raise Exception(f"No {label} found for the provided filters")
    return items


async def _merge_update(kind: str, item_id: uuid.UUID, updates: dict[str, Any]) -> str:
    """GET the item, overlay the set fields, PUT the whole object back (the backend
    replaces the entity, so unchanged scalar fields must be resent)."""
    label = _KIND_LABEL[kind]
    resp = await client.get_backend(f"/api/{kind}/{item_id}")
    if resp["status_code"] != 200:
        raise Exception(f"Failed to retrieve {label} details for update: {resp['data']}")
    existing = resp["data"]
    if not isinstance(existing, dict):
        raise Exception(f"Unexpected {label} response format while preparing update payload")
    # Some endpoints wrap the entity under a known envelope key.
    for envelope_key in (_KIND_ENVELOPE[kind], "data", "content", "result"):
        wrapped = existing.get(envelope_key)
        if isinstance(wrapped, dict):
            existing = wrapped
            break
    payload = {
        key: value
        for key, value in existing.items()
        if value is not None
        and key != "token"
        and not isinstance(value, (dict, list, tuple, set))
    }
    payload.update(updates)
    resp = await client.put_backend(
        f"/api/{kind}/update/{item_id}", data=payload, headers=_FORM_HEADERS
    )
    if resp["status_code"] == 200:
        return f"{label.capitalize()} with ID {item_id} updated successfully"
    raise Exception(f"Failed to update {label}: {resp['data']}")


async def _add_comment(kind: str, input: AddCommentToDefectOrTaskOrToDoInput) -> str:
    label = _KIND_LABEL[kind]
    payload = {
        "taskId": str(input.issueId),  # the backend uses this field name for every kind
        "commentText": input.commentText,
        "commentedBy": input.commentedBy,
    }
    resp = await client.post_backend_data(
        f"/api/{kind}/{input.issueId}/comments", data=payload, headers=_FORM_HEADERS
    )
    if resp["status_code"] == 200:
        data = resp["data"] if isinstance(resp["data"], dict) else {}
        return f"Comment added successfully to {label} {data.get('uniqueKey') or input.issueId}"
    raise Exception(f"Failed to add comment to {label}: {resp['data']}")


async def _get_comments(kind: str, item_id: uuid.UUID) -> List[GetCommentsOutput] | str:
    label = _KIND_LABEL[kind]
    resp = await client.get_backend(f"/api/{kind}/{item_id}/comments")
    if resp["status_code"] != 200:
        raise Exception(f"Failed to retrieve comments for {label}: {resp['data']}")
    comments = resp["data"]
    if isinstance(comments, dict):  # tolerate a paged/enveloped response
        comments = comments.get("content") or comments.get("data") or []
    if not comments:
        return f"No comments found for the specified {label}."
    return [GetCommentsOutput(**c) for c in comments if isinstance(c, dict)]


def _as_list(data: Any) -> list[dict[str, Any]]:
    """History endpoints return a list; tolerate a paged/enveloped dict too."""
    if isinstance(data, dict):
        data = data.get("content") or data.get("data") or []
    return [d for d in (data or []) if isinstance(d, dict)]


# ---------------------------------------------------------------- search ----


@mcp.tool("get_defects_with_filters")
async def get_defects_with_filters(
    input: GetDefectOrTaskDetailsByNameOrUniqueKeyInput,
) -> List[GetDefectOrTaskDetailsOutput]:
    """
    Retrieves defects using filters like name, unique key, priority, status, state, assignedTo, assignedBy, and createdBy.
    """
    items = await _search_items("issues", input, page_size=100)
    return [GetDefectOrTaskDetailsOutput(**d) for d in items]


@mcp.tool("get_tasks_with_filters")
async def get_tasks_with_filters(
    input: GetTasksWithFiltersInput,
) -> List[GetTaskDetailsOutput]:
    """
    Retrieves tasks using filters like name, unique key, priority, status, state,
    assignedTo, assignedBy, and createdBy. Use it to resolve a task's UUID before
    update_task / add_comment_to_task.
    """
    items = await _search_items("tasks", input, page_size=100)
    return [GetTaskDetailsOutput(**t) for t in items]


@mcp.tool("get_todos_with_filters")
async def get_todos_with_filters(
    input: GetTasksWithFiltersInput,
) -> List[GetTaskDetailsOutput]:
    """
    Retrieves todos using filters like name, unique key, priority, status, state,
    assignedTo, assignedBy, and createdBy (todo statuses are the same as task statuses).
    Use it to resolve a todo's UUID before update_todo / add_comment_to_todo.
    """
    items = await _search_items("todos", input, page_size=200)
    return [GetTaskDetailsOutput(**t) for t in items]


# --------------------------------------------------------------- defects ----


@mcp.tool("get_defect_description_or_steps")
async def get_defect_description_or_steps(input: GetDefectDescInput)-> GetDefectDescOutput:
    """
    Retrieves the description or reproducible steps for a given defect or issue.
    Args:
        input (GetDefectDescInput): Input containing details for getting a defect.
    Returns:
        GetDefectDescOutput: Output containing detals of the defect fetched.
    """
    resp = await client.get_backend(f"/api/issues/{input.id}")
    if resp['status_code'] != 200:
        raise Exception(f"Failed to retrieve defect description : {resp['data']}")

    data = resp["data"]
    return GetDefectDescOutput(
        id=str(data.get("id", "")),
        title=str(data.get("title", "")),
        uniqueKey=str(data.get("uniqueKey", "")),
        description=str(data.get('description', ""))
    )


@mcp.tool("create_defect")
async def create_defect(input: CreateDefectInput) -> CreateDefectOutput:
    """Create a new defect with default values.

    ⚠️  SKILL-SCOPED TOOL — only call after following `skills/manage-defect-or-task/SKILL.md`
    through its confirmation step (assignee picker, user confirmation), or from within the
    `defect-creator` subagent. Do NOT call directly when the user asks to create/log a defect.

    Args:
        input (CreateDefectInput): Input containing details for creating a defect.
        assignedBy defaults to createdBy when omitted. priority must be set explicitly
        (Blocker / Critical / Major / Minor) based on defect impact — see manage-defect-or-task skill.

    Returns:
        CreateDefectOutput: Output containing details of the created defect.
    """
    if not input.priority:
        raise ValueError(
            "priority is required — choose Blocker, Critical, Major, or Minor based on "
            "defect impact (see the priority rubric in the manage-defect-or-task skill)."
        )
    payload = input.model_dump(exclude={"token"}, mode="json", exclude_none=True)
    resp = await client.post_backend_data(
        "/api/issues/save", data=payload, headers=_FORM_HEADERS
    )
    if resp["status_code"] == 200:
        data = resp["data"]
        return CreateDefectOutput(
            id=str(data.get("id", "")),
            title=str(data.get("title", "")),
            uniqueKey=str(data.get("uniqueKey", "")),
        )
    else:
        raise Exception(f"Failed to create defect: {resp['data']}")


@mcp.tool("update_defect")
async def update_defect(input: UpdateDefectInput) -> str:
    """
    Update an existing defect with the provided details in the input.

    ⚠️  SKILL-SCOPED TOOL — only call after following `skills/manage-defect-or-task/SKILL.md`
    through its confirmation step (assignee picker, user confirmation), or from within the
    `defect-creator` subagent. Do NOT call directly when the user asks to update a defect.

    Only the status, state, priority, assignedTo(user name) and other fields provided in the input will be updated for the defect.
    The id field in the input is used to identify the defect to be updated.

    Args:
        input (UpdateDefectInput): Input containing details for updating a defect.
        The id field in the input is used to identify the defect to be updated. Only the fields provided in the input will be updated for the defect.
        updatedBy (user name) field in the input will be used to set the user who updated the defect.
    Returns:
        str: A message indicating the successful update of the defect.
    """
    return await _merge_update(
        "issues", input.id, input.model_dump(exclude={"id"}, mode="json", exclude_none=True)
    )


@mcp.tool("add_comment_to_defect")
async def add_comment_to_defect(input: AddCommentToDefectOrTaskOrToDoInput) -> str:
    """
    Add a comment to an existing defect. Follow the comment flow in
    `skills/manage-defect-or-task/SKILL.md` (find the defect, resolve commentedBy, confirm).

    Args:
        input (AddCommentToDefectOrTaskOrToDoInput):
        issueId is the defect's UUID (resolve it with get_defects_with_filters when you
        only have a name or unique key like DF-123). commentedBy is the author's plain
        display name (empName from get_user_details_by_id_or_email_or_unique_key) —
        never an email or UUID.

    Returns:
        str: A message confirming the comment was added.
    """
    return await _add_comment("issues", input)


@mcp.tool("get_comments_for_defect")
async def get_comments_for_defect(
    input: GetDefectTaskToDoCommentsInput,
) -> List[GetCommentsOutput] | str:
    """
    Get all comments on a defect (id = defect UUID — resolve via get_defects_with_filters).
    Read these whenever discussing a defect's state, history, or next steps: comments often
    hold the latest status, repro notes, and who is doing what.

    Returns:
        List[GetCommentsOutput] | str: the comments, or a message when there are none.
    """
    return await _get_comments("issues", input.id)


# --------------------------------------------------------------- history ----


@mcp.tool("get_history_of_task_or_defect_or_todo")
async def get_history_of_given_item(
    input: GetHistoryOfGivenItemInput,
) -> List[GetHistoryOfGivenItemOutput]:
    """
    Get the change history of a defect or task or todo: every update made to it over time
    (status/state/priority changes, reassignments, edits — who, what, when).

    Use it when the user asks how an item got to its current state, who changed or
    reassigned it, when it was reopened, or how long it has sat in a status. Not needed
    for a plain "what's the status" question — the fields and comments answer that.

    Args:
        input (GetHistoryOfGivenItemInput): identifier = the item's UUID; itemType = defect | task | todo.

    Returns:
        List[GetHistoryOfGivenItemOutput]: history entries (empty list when there are none).
    """
    # Defects live under /api/issues, not /api/defects.
    end_point = {"defect": "issues", "task": "tasks", "todo": "todos"}[input.itemType]
    resp = await client.get_backend(f"/api/{end_point}/getHistory/{input.identifier}")
    if resp["status_code"] != 200:
        raise Exception(f"Failed to retrieve history for the given item: {resp['data']}")
    return [GetHistoryOfGivenItemOutput(**h) for h in _as_list(resp["data"])]


@mcp.tool("get_history_of_given_item_by_uuid")
async def get_history_of_given_item_by_uuid(
    input: GetHistoryOfGivenItemByUUIDInput,
) -> List[GetHistoryOfGivenItemByUUIDOutput]:
    """
    Get the change history (audit trail) of any platform item by UUID — test case,
    element, util, test run, module, feature, etc. For defects/tasks/todos prefer
    get_history_of_task_or_defect_or_todo.

    Typical uses: "what changed in this test case/element/util recently, and who changed
    it?" — e.g. to check whether a newly failing test was edited just before it broke.

    Args:
        input (GetHistoryOfGivenItemByUUIDInput): id = the item's UUID (resolve names or
        unique keys to a UUID with the matching lookup tool first).

    Returns:
        List[GetHistoryOfGivenItemByUUIDOutput]: history entries (empty list when there are none).
    """
    resp = await client.get_backend(f"/adminview/v1/get-transaction/{input.id}")
    if resp["status_code"] != 200:
        raise Exception(f"Failed to retrieve history for the given item: {resp['data']}")
    return [GetHistoryOfGivenItemByUUIDOutput(**h) for h in _as_list(resp["data"])]


# ----------------------------------------------------------------- tasks ----


@mcp.tool("create_task")
async def create_task(input: CreateTaskInput) -> str:
    """
    Create a single task from exactly the details provided (no AI). Not for bulk creation.

    ⚠️  SKILL-SCOPED TOOL — only call after following `skills/manage-defect-or-task/SKILL.md`
    through its confirmation step (assignee picker, user confirmation), or from within the
    `defect-creator` subagent. Do NOT call directly when the user asks to create a task.

    Args:
        input (CreateTaskInput): projectId / companyId / userId come from config.json.
        createdBy and every other *By / assignedTo field is a plain display name (empName
        from get_user_details_by_id_or_email_or_unique_key) — never an email or UUID.
        Pick the assignee via get_users_assigned_to_project and pass both assignedTo
        (name) and assignedToUUID. module / feature are UUIDs — resolve them with
        get_module_id_by_name_or_unique_key / get_feature_id_by_name_or_unique_key.
        assignedBy defaults to createdBy; priority defaults to Minor; startDate to today
        and targetDate to today + 3 days (dd-mm-yyyy).

    Returns:
        str: A message confirming the task was created.
    """
    # Unset fields are left out rather than sent as empty strings, which the backend
    # would try to parse (e.g. "" for a sprint UUID).
    payload = input.model_dump(mode="json", exclude_none=True)
    resp = await client.post_backend_data(
        "/api/tasks/save", data=payload, headers=_FORM_HEADERS
    )
    if resp["status_code"] == 200:
        data = resp["data"] if isinstance(resp["data"], dict) else {}
        key = data.get("uniqueKey")
        suffix = f" ({key}, id {data.get('id')})" if key else ""
        return f"Task '{input.title}' created successfully{suffix}."
    raise Exception(f"Failed to create task: {resp['data']}")


@mcp.tool("update_task")
async def update_task(input: UpdateTaskInput) -> str:
    """
    Update an existing task. Only the fields set in the input change; everything else
    is carried over from the task's current state.

    ⚠️  SKILL-SCOPED TOOL — only call after following `skills/manage-defect-or-task/SKILL.md`
    through its confirmation step (assignee picker, user confirmation), or from within the
    `defect-creator` subagent. Do NOT call directly when the user asks to update a task.

    Args:
        input (UpdateTaskInput): id identifies the task. updatedBy is the display name of
        the user making the change. assignedToUUID is always required: when reassigning,
        pass the new assignee's name + UUID (from get_users_assigned_to_project); when
        not, pass the current assignee's UUID so the assignment isn't changed.

    Returns:
        str: A message confirming the task was updated.
    """
    return await _merge_update(
        "tasks", input.id, input.model_dump(exclude={"id"}, mode="json", exclude_none=True)
    )


@mcp.tool("add_comment_to_task")
async def add_comment_to_task(input: AddCommentToDefectOrTaskOrToDoInput) -> str:
    """
    Add a comment to an existing task. Follow the comment flow in
    `skills/manage-defect-or-task/SKILL.md` (find the task, resolve commentedBy, confirm).

    Args:
        input (AddCommentToDefectOrTaskOrToDoInput): issueId is the task's UUID.
        commentedBy is the author's plain display name (empName) — never an email or UUID.

    Returns:
        str: A message confirming the comment was added.
    """
    return await _add_comment("tasks", input)


@mcp.tool("get_comments_for_task")
async def get_comments_for_task(
    input: GetDefectTaskToDoCommentsInput,
) -> List[GetCommentsOutput] | str:
    """
    Get all comments on a task (id = task UUID — resolve via get_tasks_with_filters).
    Read these whenever discussing a task's state, history, or next steps: comments often
    hold the latest status, blockers, and who is doing what.

    Returns:
        List[GetCommentsOutput] | str: the comments, or a message when there are none.
    """
    return await _get_comments("tasks", input.id)


# ----------------------------------------------------------------- todos ----


@mcp.tool("create_todo")
async def create_todo(input: CreateToDoInput) -> CreateToDoOutput:
    """
    Create a single todo from exactly the details provided (no AI).

    ⚠️  SKILL-SCOPED TOOL — only call after following `skills/manage-defect-or-task/SKILL.md`
    through its confirmation step (assignee picker, user confirmation), or from within the
    `defect-creator` subagent. Do NOT call directly when the user asks to create a todo.

    Args:
        input (CreateToDoInput): projectId / companyId / userId come from config.json.
        createdBy / assignedTo / assignedBy / updatedBy are plain display names (empName)
        — never an email or UUID. Pick the assignee via get_users_assigned_to_project and
        pass both assignedTo (name) and assignedToUUID. assignedBy defaults to createdBy;
        priority defaults to Minor; startDate to today and targetDate to today + 3 days
        (dd-mm-yyyy). Todos have no module / feature.

    Returns:
        CreateToDoOutput: id, title, uniqueKey and status of the created todo.
    """
    payload = input.model_dump(mode="json", exclude_none=True)
    resp = await client.post_backend_data(
        "/api/todos/save", data=payload, headers=_FORM_HEADERS
    )
    if resp["status_code"] != 200:
        raise Exception(f"Failed to create todo: {resp['data']}")
    data = resp["data"] if isinstance(resp["data"], dict) else {}
    return CreateToDoOutput(
        id=str(data.get("id", "")),
        title=str(data.get("title", input.title)),
        uniqueKey=data.get("uniqueKey"),
        status=str(data.get("status", "")),
    )


@mcp.tool("update_todo")
async def update_todo(input: UpdateToDoInput) -> str:
    """
    Update an existing todo. Only the fields set in the input change; everything else
    is carried over from the todo's current state.

    ⚠️  SKILL-SCOPED TOOL — only call after following `skills/manage-defect-or-task/SKILL.md`
    through its confirmation step (assignee picker, user confirmation), or from within the
    `defect-creator` subagent. Do NOT call directly when the user asks to update a todo.

    Args:
        input (UpdateToDoInput): id identifies the todo. updatedBy is the display name of
        the user making the change. assignedToUUID is always required: when reassigning,
        pass the new assignee's name + UUID (from get_users_assigned_to_project); when
        not, pass the current assignee's UUID so the assignment isn't changed.

    Returns:
        str: A message confirming the todo was updated.
    """
    return await _merge_update(
        "todos", input.id, input.model_dump(exclude={"id"}, mode="json", exclude_none=True)
    )


@mcp.tool("add_comment_to_todo")
async def add_comment_to_todo(input: AddCommentToDefectOrTaskOrToDoInput) -> str:
    """
    Add a comment to an existing todo. Follow the comment flow in
    `skills/manage-defect-or-task/SKILL.md` (find the todo, resolve commentedBy, confirm).

    Args:
        input (AddCommentToDefectOrTaskOrToDoInput): issueId is the todo's UUID (resolve via
        get_todos_with_filters). commentedBy is the author's plain display name (empName).

    Returns:
        str: A message confirming the comment was added.
    """
    return await _add_comment("todos", input)


@mcp.tool("get_comments_for_todo")
async def get_comments_for_todo(
    input: GetDefectTaskToDoCommentsInput,
) -> List[GetCommentsOutput] | str:
    """
    Get all comments on a todo (id = todo UUID — resolve via get_todos_with_filters).
    Read these whenever discussing a todo's state or next steps.

    Returns:
        List[GetCommentsOutput] | str: the comments, or a message when there are none.
    """
    return await _get_comments("todos", input.id)


# ------------------------------------------------------ test case / util updates ----


class _UpdateError(Exception):
    pass


def _unwrap(data: Any) -> dict[str, Any]:
    """Return the entity dict, tolerating a {"data"|"content"|...: {...}} envelope."""
    if not isinstance(data, dict):
        raise _UpdateError(f"Unexpected response format: {data!r}"[:300])
    for key in ("data", "content", "result"):
        if isinstance(data.get(key), dict):
            return data[key]
    return data


async def _get_test_case(test_case_id: str) -> dict[str, Any]:
    resp = await client.get_backend(f"/testcases/v1/get/{test_case_id}")
    if resp["status_code"] != 200:
        raise _UpdateError(f"Could not read test case {test_case_id}: {resp['data']}")
    return _unwrap(resp["data"])


async def _missing_refs(element_ids: list[str], util_ids: list[str]) -> list[str]:
    """Return a description of every newly referenced element/util that doesn't exist."""

    async def _el(eid: str) -> str | None:
        r = await client.get_backend(f"/elements/v1/{eid}")
        return None if r["status_code"] == 200 else f"element {eid}"

    async def _ut(uid: str) -> str | None:
        r = await client.get_backend(f"/utils/v1/get-util/{uid}")
        return None if r["status_code"] == 200 else f"util {uid}"

    found = await asyncio.gather(
        *[_el(e) for e in element_ids], *[_ut(u) for u in util_ids]
    )
    return [m for m in found if m]


def _apply_test_data(
    current_raw: Any,
    set_entries: list[TestDataEntry] | None,
    remove_fields: list[str] | None,
    removed_util_ids: list[str],
) -> tuple[step_diff.TestDataRows, step_diff.TestDataRows, list[str]]:
    """Return (old_rows, new_rows, dropped_override_keys)."""
    old_rows = step_diff.parse_test_data(current_raw)
    set_fields = {e.field: {"value": e.value, "type": e.type} for e in set_entries or []}
    new_rows, dropped = step_diff.merge_test_data(
        old_rows, set_fields, remove_fields, removed_util_ids
    )
    return old_rows, new_rows, dropped


def _file_changes(current: list[Any] | None, new: list[uuid.UUID]) -> dict[str, Any]:
    old_ids = [str(f) for f in current or []]
    new_ids = [str(f) for f in new]
    added, removed = step_diff.diff_ids(old_ids, new_ids)
    if not added and not removed:
        return {}
    return {
        "fileIds": step_diff.unique(new_ids),
        "addedFileIds": added,
        "removedFileIds": removed,
    }


async def _update_one_test_case(tc: UpdateTestCaseInput) -> dict[str, Any]:
    tc_id = str(tc.id)
    result: dict[str, Any] = {"id": tc_id, "status": "failed"}
    warnings: list[str] = []
    try:
        current = await _get_test_case(tc_id)
        result["uniqueKey"] = current.get("uniqueKey")
        result["testCaseName"] = current.get("testCaseName")

        payload: dict[str, Any] = {"id": tc_id, "userName": tc.userName}
        for f in ("testCaseName", "description", "severity", "testMethod"):
            val = getattr(tc, f)
            if val is not None and val != current.get(f):
                payload[f] = val

        # -- steps → element/util link diffs (Swagger names: elements / utils)
        old_steps = step_diff.normalize_steps(current.get("testSteps"))
        new_steps = old_steps
        removed_utils: list[str] = []
        if tc.testSteps is not None:
            new_steps = step_diff.normalize_steps(tc.testSteps)
        if new_steps != old_steps:
            new_el = step_diff.extract_element_ids(new_steps)
            new_ut = step_diff.extract_util_ids(new_steps)
            added_el, removed_el = step_diff.diff_ids(
                step_diff.extract_element_ids(old_steps), new_el
            )
            added_ut, removed_utils = step_diff.diff_ids(
                step_diff.extract_util_ids(old_steps), new_ut
            )
            missing = await _missing_refs(added_el, added_ut)
            if missing:
                raise _UpdateError(
                    "New steps reference items that don't exist: " + ", ".join(missing)
                )
            payload.update(
                testSteps=new_steps,
                elements=new_el,
                utils=new_ut,
                addedElementIds=added_el,
                removedElementIds=removed_el,
                addedUtilIds=added_ut,
                removedUtilIds=removed_utils,
            )
            result.update(
                addedElementIds=added_el,
                removedElementIds=removed_el,
                addedUtilIds=added_ut,
                removedUtilIds=removed_utils,
            )

        if tc.fileIds is not None:
            payload.update(_file_changes(current.get("fileIds"), tc.fileIds))

        # -- test data: backend replaces it wholesale, so send the merged full set
        new_rows = None
        if tc.setTestData or tc.removeTestDataFields or removed_utils:
            old_rows, rows, dropped = _apply_test_data(
                current.get("testData"), tc.setTestData, tc.removeTestDataFields,
                removed_utils,
            )
            if dropped:
                warnings.append(
                    "Dropped test data overrides for removed utils: " + ", ".join(dropped)
                )
            if rows != old_rows:
                new_rows = rows
                payload.update(step_diff.to_test_data_payload(rows))

        if tc.testSteps is not None:
            try:
                rows_now = (
                    new_rows
                    if new_rows is not None
                    else step_diff.parse_test_data(current.get("testData"))
                )
            except ValueError:
                rows_now = []
            keys = set().union(*rows_now) if rows_now else set()
            missing_ph = [p for p in step_diff.extract_placeholders(new_steps) if p not in keys]
            if missing_ph:
                warnings.append(
                    "Steps use placeholders with no test data value: "
                    + ", ".join(f"<{p}>" for p in missing_ph)
                )

        if set(payload) == {"id", "userName"}:
            result["status"] = "unchanged"
            return result

        resp = await client.patch_backend("/testcases/v1/update", payload)
        if resp["status_code"] != 200:
            raise _UpdateError(f"Update rejected ({resp['status_code']}): {resp['data']}")

        # -- read back: the backend has silently dropped writes before
        after = await _get_test_case(tc_id)
        problems: list[str] = []
        if "testSteps" in payload and step_diff.normalize_steps(after.get("testSteps")) != new_steps:
            problems.append("testSteps")
        for f in ("testCaseName", "description", "severity", "testMethod"):
            if f in payload and after.get(f) != payload[f]:
                problems.append(f)
        if new_rows is not None:
            try:
                if step_diff.parse_test_data(after.get("testData")) != new_rows:
                    problems.append("testData")
            except ValueError:
                problems.append("testData")
        if problems:
            result["status"] = "unverified"
            warnings.append(
                "Update returned 200 but read-back differs for: " + ", ".join(problems)
            )
        else:
            result["status"] = "updated"
        result["updatedFields"] = sorted(
            k for k in payload if k in (
                "testSteps", "testCaseName", "description", "severity", "testMethod",
                "testData", "fileIds",
            )
        )
    except Exception as e:
        result["error"] = str(e)
    if warnings:
        result["warnings"] = warnings
    return result


@mcp.tool()
async def update_one_or_more_test_cases(
    test_cases: list[UpdateTestCaseInput],
) -> list[dict[str, Any]]:
    """
    Update existing test cases (PATCH /testcases/v1/update), at most 5 at a time.

    ONLY call this from the update-test-case skill, after the user has seen the diff
    and confirmed it.

    Per test case, set only what changes: testSteps (the COMPLETE new step list),
    testCaseName, description (<=300 chars), severity, testMethod, setTestData /
    removeTestDataFields (merged into the existing test data, which is resent in full),
    fileIds (complete new list). userName must be a plain display name (empName).

    Element/util links are computed from old vs new steps — never pass them. New
    el:/util references are checked to exist before sending. Override keys
    (<field>_iN_<util-uuid>) of utils removed from the steps are dropped.

    Every update is read back. Returns one result per input, in order, with status
    "updated" | "unchanged" | "unverified" (200 but read-back differs) | "failed",
    plus uniqueKey, added/removed element & util IDs, warnings, and error.
    """
    return await _gather_limited(test_cases, _update_one_test_case)


async def _find_util(
    unique_key: str | None, util_id: str | None, project_id: str
) -> dict[str, Any]:
    """Look a util up through get-all-utils (the read that returns featureId,
    utilTestCaseSteps, testData and elementIds)."""
    query = unique_key
    if not query:
        r = await client.get_backend(f"/utils/v1/get-util/{util_id}")
        if r["status_code"] != 200:
            raise _UpdateError(f"Could not read util {util_id}: {r['data']}")
        query = _unwrap(r["data"]).get("utilName")
        if not query:
            raise _UpdateError(f"Util {util_id} has no name to search by")
    params = {
        "query": query, "testMode": "", "feature": "", "module": "",
        "page": 0, "size": 50, "status": "false", "deleted": "false",
    }
    r = await client.get_backend(f"/utils/v1/get-all-utils/{project_id}", params=params)
    if r["status_code"] != 200:
        raise _UpdateError(f"Could not search utils: {r['data']}")
    for item in (r["data"] or {}).get("content", []):
        if unique_key and str(item.get("uniqueKey", "")).lower() != unique_key.lower():
            continue
        if util_id and str(item.get("id", "")).lower() != util_id.lower():
            continue
        return item
    raise _UpdateError(f"Util not found: {unique_key or util_id}")


async def _update_one_util(u: UpdateUtilInput) -> dict[str, Any]:
    result: dict[str, Any] = {"uniqueKey": u.uniqueKey, "id": str(u.id) if u.id else None,
                              "status": "failed"}
    warnings: list[str] = []
    try:
        project_id = _project(u.projectId)
        util = await _find_util(u.uniqueKey, str(u.id) if u.id else None, project_id)
        util_id = str(util["id"])
        result.update(id=util_id, uniqueKey=util.get("uniqueKey"), utilName=util.get("utilName"))
        if not util.get("featureId"):
            raise _UpdateError("Util has no featureId in the backend response")

        old_steps = step_diff.normalize_steps(util.get("utilTestCaseSteps"))
        new_steps = old_steps
        if u.utilTestCaseSteps is not None:
            new_steps = step_diff.normalize_steps(u.utilTestCaseSteps)

        # UpdateUtilDto requires these on every call, changed or not.
        payload: dict[str, Any] = {
            "id": util_id,
            "projectId": str(util.get("projectId") or project_id),
            "utilName": util.get("utilName"),
            "testMode": util.get("testMode"),
            "module": util.get("module"),
            "feature": str(util["featureId"]),
            "utilTestCaseSteps": new_steps,
            "userName": u.userName,
        }
        changed = False

        if new_steps != old_steps:
            changed = True
            new_el = step_diff.extract_element_ids(new_steps)
            # The util read returns its linked elementIds — diff against those.
            old_el = util.get("elementIds") or step_diff.extract_element_ids(old_steps)
            added_el, removed_el = step_diff.diff_ids(old_el, new_el)
            missing = await _missing_refs(added_el, [])
            if missing:
                raise _UpdateError(
                    "New steps reference items that don't exist: " + ", ".join(missing)
                )
            payload.update(
                elementIds=new_el, addedElementIds=added_el, removedElementIds=removed_el
            )
            result.update(addedElementIds=added_el, removedElementIds=removed_el)

        if u.fileIds is not None:
            fc = _file_changes(util.get("fileIds"), u.fileIds)
            if fc:
                changed = True
                payload.update(fc)

        new_rows = None
        if u.setTestData or u.removeTestDataFields:
            old_rows, rows, _ = _apply_test_data(
                util.get("testData"), u.setTestData, u.removeTestDataFields, []
            )
            if rows != old_rows:
                changed = True
                new_rows = rows
                payload["testData"] = step_diff.to_test_data_payload(rows)["testData"]

        if not changed:
            result["status"] = "unchanged"
            return result

        resp = await client.patch_backend("/utils/v1/update", payload)
        if resp["status_code"] != 200:
            raise _UpdateError(f"Update rejected ({resp['status_code']}): {resp['data']}")

        after = await _find_util(util.get("uniqueKey"), util_id, project_id)
        problems = []
        if step_diff.normalize_steps(after.get("utilTestCaseSteps")) != new_steps:
            problems.append("utilTestCaseSteps")
        if new_rows is not None:
            try:
                if step_diff.parse_test_data(after.get("testData")) != new_rows:
                    problems.append("testData")
            except ValueError:
                problems.append("testData")
        if problems:
            result["status"] = "unverified"
            warnings.append(
                "Update returned 200 but read-back differs for: " + ", ".join(problems)
            )
        else:
            result["status"] = "updated"
    except Exception as e:
        result["error"] = str(e)
    if warnings:
        result["warnings"] = warnings
    return result


@mcp.tool()
async def update_one_or_more_utils(utils: list[UpdateUtilInput]) -> list[dict[str, Any]]:
    """
    Update existing utils (PATCH /utils/v1/update), at most 5 at a time.

    ONLY call this from the update-test-case skill, after the user has confirmed —
    a util change affects EVERY test case that calls it.

    Identify each util by uniqueKey (e.g. "Util-03890", preferred) or id. Set only what
    changes: utilTestCaseSteps (COMPLETE new list; 'execute util' is rejected — a util
    can't call a util), setTestData / removeTestDataFields (the util's default data),
    fileIds (complete new list). userName must be a plain display name (empName).

    projectId/utilName/testMode/module/feature are filled from the current util.
    Element links are diffed against the util's current elementIds. Every update is
    read back. Returns one result per input with status "updated" | "unchanged" |
    "unverified" | "failed".
    """
    return await _gather_limited(utils, _update_one_util)


@mcp.tool()
async def get_util_or_element_dependencies(
    kind: Literal["util", "element"], ids: list[str]
) -> list[dict[str, Any]]:
    """
    List what depends on each util or element: test cases, test runs, test suites,
    utils, features (lists of names/keys as the backend returns them).

    Call this before editing a shared util (update_one_or_more_utils) or element
    (update_element) to show the user every test case the change will affect.
    Returns one result per ID; errors are reported inline.
    """
    path = "/utils/v1/dependency/{}" if kind == "util" else "/elements/v1/{}/test-cases"

    async def _one(item_id: str) -> dict[str, Any]:
        resp = await client.get_backend(path.format(item_id))
        if resp["status_code"] != 200:
            return {"id": item_id, "error": f"Failed to fetch dependencies: {resp['data']}"}
        data = resp["data"] or {}
        return {
            "id": item_id,
            **{
                k: data.get(k) or []
                for k in ("testCases", "testRuns", "testSuites", "utils", "features")
            },
        }

    return list(await asyncio.gather(*[_one(i) for i in ids]))


@mcp.tool()
async def get_test_case_details(test_case_ids: list[str]) -> list[dict[str, Any]]:
    """
    Read the full current content of one or more test cases by UUID
    (GET /testcases/v1/get/{id}): name, description, severity, testMethod, testMode,
    steps (one per item), parsed test data rows, fileIds, and the element/util IDs the
    steps reference.

    Use this before drafting an update with update_one_or_more_test_cases — the update
    takes the COMPLETE new step list. Errors are reported inline per ID.
    """

    async def _one(tc_id: str) -> dict[str, Any]:
        try:
            tc = await _get_test_case(tc_id)
        except Exception as e:
            return {"id": tc_id, "error": str(e)}
        steps = step_diff.normalize_steps(tc.get("testSteps"))
        try:
            test_data: Any = step_diff.parse_test_data(tc.get("testData"))
        except ValueError:
            test_data = tc.get("testData")  # raw — couldn't parse
        return {
            "id": tc.get("id", tc_id),
            "uniqueKey": tc.get("uniqueKey"),
            "testCaseName": tc.get("testCaseName"),
            "description": tc.get("description"),
            "module": tc.get("module"),
            "feature": tc.get("feature"),
            "featureId": tc.get("featureId"),
            "severity": tc.get("severity"),
            "testMode": tc.get("testMode"),
            "testMethod": tc.get("testMethod"),
            "testSteps": steps.split("\n") if steps else [],
            "testData": test_data,
            "fileIds": tc.get("fileIds") or [],
            "elementIds": step_diff.extract_element_ids(steps),
            "utilIds": step_diff.extract_util_ids(steps),
        }

    return list(await asyncio.gather(*[_one(i) for i in test_case_ids]))
