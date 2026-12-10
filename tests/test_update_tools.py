"""Offline tests for test case / util updates and batch element creation.

A small stateful fake backend stands in for autopilot_be: GETs return the stored
entity, PATCHes apply the payload, so the read-back verification is exercised too.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("PLATFORM_API_KEY", "testkey123")
os.environ.setdefault("PLATFORM_PROJECT_ID", "3fa85f64-5717-4562-b3fc-2c963f66afa6")
os.environ.setdefault("PLATFORM_USER_ID", "3fa85f64-5717-4562-b3fc-2c963f66afa6")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402
import pydantic  # noqa: E402
import pytest  # noqa: E402

from server import client, step_diff, tools  # noqa: E402
from server.request_response_model import (  # noqa: E402
    ElementCreationInput,
    TestDataEntry as TDEntry,
    UpdateTestCaseInput,
    UpdateUtilInput,
)

PROJECT_ID = "3fa85f64-5717-4562-b3fc-2c963f66afa6"
TC_ID = "d8af1711-1bfb-4e33-8c1b-ab101cf4fd4f"
FEATURE_ID = "11111111-2222-3333-4444-555555555555"

U1, U2, U3, U4, U5 = (
    "0319edbd-2547-4b3f-88a1-e9ed583ccf4e",
    "dfe58b97-6f74-4dc2-91b9-e4a0a8bb8443",
    "bf03d742-b399-403b-b0ff-6c86c0f7a065",
    "d375ea84-e7b4-4af5-aaaa-28ca43e8f762",
    "06022810-5f2b-4c75-a82f-4ff19707995c",
)
E1, E2, E3, E4, E5, E6 = (
    "24ae67f2-757d-4aad-8469-7f9cce10fec8",
    "8553c2e5-4580-4dc1-9aef-9fbae266e4fb",
    "f599e855-fb4e-47d8-9666-30567c9c3c3d",
    "1cdda8a8-2bbd-4d42-abf6-7418d20996a1",
    "6c0540af-b41c-416e-aa1f-f3f1abd536b5",
    "d68964c3-7e5a-44c4-8637-0ef10762ec49",
)
E_OLD = "0b766e5b-ec07-4053-83c1-9b86ae8bbb04"
MISSING = "99999999-9999-9999-9999-999999999999"

# Steps from the sample update payload the user shared.
SAMPLE_STEPS = (
    f'execute util "{U1}"\nexecute util "{U2}"\nexecute util "{U3}"\nexecute util "{U4}"\n'
    f'click on "el:{E1}"\nclick on "el:{E2}"\nclick on "el:{E3}"\n'
    f'enter "<no_match_title>" in "el:{E4}"\n'
    f'check number of elements "el:{E5}" is equal to 0\n'
    f'execute util "{U5}"\nwait for 5 seconds\nclick on "el:{E6}"'
)
UNICODE = "Story #1 ä ö ü 漢字 !@$%"


class FakeBackend:
    def __init__(self):
        self.calls: list[httpx.Request] = []
        self.test_cases: dict[str, dict] = {}
        self.utils: dict[str, dict] = {}
        self.ignore_steps_on_patch = False
        self.in_flight = 0
        self.max_in_flight = 0

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path
        if request.method == "PATCH" or (request.method == "POST" and path == "/elements/v1"):
            self.in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self.in_flight)
            await asyncio.sleep(0.01)
            self.in_flight -= 1

        if path.startswith("/testcases/v1/get/"):
            tc = self.test_cases.get(path.rsplit("/", 1)[1])
            return httpx.Response(200, json=tc) if tc else httpx.Response(404, json={})
        if path == "/testcases/v1/update":
            body = json.loads(request.content)
            tc = self.test_cases[body["id"]]
            for k in ("testCaseName", "description", "severity", "testMethod", "fileIds"):
                if k in body:
                    tc[k] = body[k]
            if "testSteps" in body and not self.ignore_steps_on_patch:
                tc["testSteps"] = body["testSteps"]
            if "testData" in body:
                tc["testData"] = json.dumps(body["testData"])
            return httpx.Response(200, json=tc)
        if path.startswith("/elements/v1/"):
            eid = path.rsplit("/", 1)[1]
            return httpx.Response(404 if eid == MISSING else 200, json={"id": eid})
        if path == "/elements/v1":
            body = json.loads(request.content)
            if body["name"] == "bad":
                return httpx.Response(400, json={"detail": "duplicate"})
            return httpx.Response(
                200, json={"id": MISSING.replace("9", "1"), "name": body["name"],
                           "selector": body["selector"], "createdBy": body["createdBy"]},
            )
        if path.startswith("/utils/v1/get-util/"):
            uid = path.rsplit("/", 1)[1]
            u = self.utils.get(uid)
            if uid == MISSING:
                return httpx.Response(404, json={})
            return httpx.Response(200, json=u or {"id": uid, "utilName": "x"})
        if path.startswith("/utils/v1/get-all-utils/"):
            q = request.url.params.get("query", "").lower()
            content = [
                u for u in self.utils.values()
                if q in u["uniqueKey"].lower() or q in u["utilName"].lower()
            ]
            return httpx.Response(200, json={"content": content, "last": True})
        if path == "/utils/v1/update":
            body = json.loads(request.content)
            u = self.utils[body["id"]]
            u["utilTestCaseSteps"] = body["utilTestCaseSteps"]
            if "testData" in body:
                u["testData"] = json.dumps(body["testData"])
            if "elementIds" in body:
                u["elementIds"] = body["elementIds"]
            return httpx.Response(200, json=u)
        return httpx.Response(404, json={"detail": f"unhandled {path}"})

    def patches(self, path: str) -> list[dict]:
        return [
            json.loads(r.content) for r in self.calls
            if r.method == "PATCH" and r.url.path == path
        ]


@pytest.fixture
def backend():
    fake = FakeBackend()
    fake.test_cases[TC_ID] = {
        "id": TC_ID,
        "uniqueKey": "TC-100",
        "testCaseName": "Deleted items search",
        "description": "old description",
        "severity": "Major",
        "testMethod": "Functional -Ve",
        "testSteps": SAMPLE_STEPS.replace("\n", "\r\n"),  # backend stores CRLF
        "testData": json.dumps([{"data": {
            f"title_i1_{U3}": {"value": UNICODE, "type": "text"},
            f"story_title_i1_{U4}": {"value": UNICODE, "type": "text"},
            "no_match_title": {"value": "zzz", "type": "text"},
        }}]),
        "fileIds": [],
    }
    fake.utils[U1] = {
        "id": U1, "uniqueKey": "Util-03890", "utilName": "Login", "projectId": PROJECT_ID,
        "testMode": "Web", "module": "Auth", "feature": "Login", "featureId": FEATURE_ID,
        "utilTestCaseSteps": f'enter "<email>" in "el:{E1}"\r\nclick on "el:{E_OLD}"',
        "testData": json.dumps([{"data": {"email": {"value": "a@b.c", "type": "text"}}}]),
        "elementIds": [E1, E_OLD], "fileIds": [],
    }
    client._client = httpx.AsyncClient(
        transport=httpx.MockTransport(fake), headers=client._headers()
    )
    return fake


# ---------------------------------------------------------------- step_diff ----

def test_extract_ids_from_sample_payload():
    assert step_diff.extract_element_ids(SAMPLE_STEPS) == [E1, E2, E3, E4, E5, E6]
    assert step_diff.extract_util_ids(SAMPLE_STEPS) == [U1, U2, U3, U4, U5]
    assert step_diff.extract_placeholders(SAMPLE_STEPS) == ["no_match_title"]


def test_diff_ids_matches_user_example_two():
    old = f'click on "el:{E1}"\nclick on "el:{E_OLD}"\nclick on "el:{E2}"'
    new = f'click on "el:{E1}"\nclick on "el:{E2}"'
    added, removed = step_diff.diff_ids(
        step_diff.extract_element_ids(old), step_diff.extract_element_ids(new)
    )
    assert added == [] and removed == [E_OLD]


def test_test_data_merge_reproduces_ui_call_two():
    """Call 1 state + one new field == the full set the UI sent in call 2."""
    call1 = [{"data": {
        f"title_i1_{U3}": {"value": UNICODE, "type": "text"},
        f"story_title_i1_{U4}": {"value": UNICODE, "type": "text"},
    }}]
    rows, _ = step_diff.merge_test_data(
        step_diff.parse_test_data(json.dumps(call1, ensure_ascii=False)),
        {f"description_i1_{U3}": {"value": "kadjfslaksjf", "type": "text"}},
    )
    wire = step_diff.to_test_data_payload(rows)
    assert list(wire["testData"][0]["data"]) == [
        f"title_i1_{U3}", f"story_title_i1_{U4}", f"description_i1_{U3}",
    ]
    assert [h["name"] for h in wire["headers"]] == list(wire["testData"][0]["data"])
    assert wire["rows"] == [[UNICODE, UNICODE, "kadjfslaksjf"]]


def test_merge_drops_overrides_of_removed_utils():
    rows = [{f"title_i1_{U3}": {"value": "a"}, f"title_i2_{U3}": {"value": "b"},
             "keep": {"value": "c"}}]
    new, dropped = step_diff.merge_test_data(rows, removed_util_ids=[U3.upper()])
    assert list(new[0]) == ["keep"]
    assert dropped == [f"title_i1_{U3}", f"title_i2_{U3}"]


def test_parse_test_data_rejects_garbage():
    with pytest.raises(ValueError):
        step_diff.parse_test_data("{not json")


# ------------------------------------------------------------------- models ----

def test_user_name_must_be_display_name():
    for bad in ("ram@oniesoft.in", "15eb541f-2dbe-403f-8191-9e1ad15fc0ef"):
        with pytest.raises(pydantic.ValidationError):
            UpdateTestCaseInput(id=TC_ID, userName=bad, description="new desc")


def test_update_requires_a_change():
    with pytest.raises(pydantic.ValidationError):
        UpdateTestCaseInput(id=TC_ID, userName="ram")


def test_util_steps_cannot_call_a_util():
    with pytest.raises(pydantic.ValidationError, match="cannot call another util"):
        UpdateUtilInput(uniqueKey="Util-1", userName="ram",
                        utilTestCaseSteps=[f'execute util "{U2}"'])


# -------------------------------------------------------- test case updates ----

async def test_test_data_only_update_sends_no_link_fields(backend):
    [res] = await tools.update_one_or_more_test_cases([
        UpdateTestCaseInput(
            id=TC_ID, userName="ram",
            setTestData=[TDEntry(field=f"description_i1_{U3}", value="kadjfslaksjf")],
        )
    ])
    assert res["status"] == "updated", res
    [body] = backend.patches("/testcases/v1/update")
    for k in ("elements", "utils", "elementIds", "utilIds", "addedElementIds",
              "removedElementIds", "addedUtilIds", "removedUtilIds", "testSteps"):
        assert k not in body
    data = body["testData"][0]["data"]
    assert data[f"title_i1_{U3}"]["value"] == UNICODE  # unchanged fields resent
    assert data[f"description_i1_{U3}"] == {"value": "kadjfslaksjf", "type": "text"}
    assert len(body["headers"]) == len(data) == 4


async def test_steps_update_uses_swagger_field_names_and_diffs(backend):
    new_steps = SAMPLE_STEPS.split("\n")
    new_steps.remove(f'execute util "{U3}"')          # drop a util with an override
    new_steps.remove(f'click on "el:{E3}"')           # drop an element
    new_steps.insert(5, f'click on "el:{E_OLD}"')     # add an element
    [res] = await tools.update_one_or_more_test_cases(
        [UpdateTestCaseInput(id=TC_ID, userName="ram", testSteps=new_steps)]
    )
    assert res["status"] == "updated", res
    [body] = backend.patches("/testcases/v1/update")
    assert "elementIds" not in body and "utilIds" not in body
    assert body["utils"] == [U1, U2, U4, U5]
    assert body["addedElementIds"] == [E_OLD]
    assert body["removedElementIds"] == [E3]
    assert body["addedUtilIds"] == [] and body["removedUtilIds"] == [U3]
    assert f"title_i1_{U3}" not in body["testData"][0]["data"]
    assert any("Dropped test data overrides" in w for w in res["warnings"])


async def test_unchanged_steps_are_not_sent(backend):
    [res] = await tools.update_one_or_more_test_cases(
        [UpdateTestCaseInput(id=TC_ID, userName="ram", testSteps=SAMPLE_STEPS)]
    )
    assert res["status"] == "unchanged"
    assert backend.patches("/testcases/v1/update") == []


async def test_missing_new_element_fails_before_patch(backend):
    [res] = await tools.update_one_or_more_test_cases([
        UpdateTestCaseInput(id=TC_ID, userName="ram",
                            testSteps=SAMPLE_STEPS + f'\nclick on "el:{MISSING}"')
    ])
    assert res["status"] == "failed" and MISSING in res["error"]
    assert backend.patches("/testcases/v1/update") == []


async def test_placeholder_without_test_data_warns(backend):
    [res] = await tools.update_one_or_more_test_cases([
        UpdateTestCaseInput(id=TC_ID, userName="ram",
                            testSteps=SAMPLE_STEPS + f'\nenter "<new_value>" in "el:{E4}"')
    ])
    assert res["status"] == "updated"
    assert any("<new_value>" in w for w in res["warnings"])


async def test_read_back_mismatch_is_unverified(backend):
    backend.ignore_steps_on_patch = True
    [res] = await tools.update_one_or_more_test_cases([
        UpdateTestCaseInput(id=TC_ID, userName="ram", testSteps=SAMPLE_STEPS + "\nwait for 1 seconds")
    ])
    assert res["status"] == "unverified"
    assert any("testSteps" in w for w in res["warnings"])


async def test_batch_is_capped_at_five_parallel_and_isolates_failures(backend):
    ids = [f"00000000-0000-0000-0000-{i:012d}" for i in range(12)]
    for i in ids:
        backend.test_cases[i] = {**backend.test_cases[TC_ID], "id": i}
    inputs = [UpdateTestCaseInput(id=i, userName="ram", description=f"desc {i}") for i in ids]
    inputs.append(UpdateTestCaseInput(id=MISSING, userName="ram", description="nope"))
    results = await tools.update_one_or_more_test_cases(inputs)
    assert [r["status"] for r in results] == ["updated"] * 12 + ["failed"]
    assert 1 < backend.max_in_flight <= tools.MAX_PARALLEL_WRITES


# ------------------------------------------------------------- util updates ----

async def test_util_update_by_unique_key(backend):
    [res] = await tools.update_one_or_more_utils([
        UpdateUtilInput(uniqueKey="Util-03890", userName="ram",
                        utilTestCaseSteps=[f'enter "<email>" in "el:{E1}"',
                                           f'click on "el:{E2}"'])
    ])
    assert res["status"] == "updated", res
    [body] = backend.patches("/utils/v1/update")
    assert body["feature"] == FEATURE_ID           # UUID, not the feature name
    assert body["projectId"] == PROJECT_ID
    assert body["utilName"] == "Login" and body["testMode"] == "Web"
    assert body["elementIds"] == [E1, E2]
    assert body["addedElementIds"] == [E2] and body["removedElementIds"] == [E_OLD]
    assert "testData" not in body


async def test_util_update_by_id_and_test_data(backend):
    [res] = await tools.update_one_or_more_utils([
        UpdateUtilInput(id=U1, userName="ram",
                        setTestData=[TDEntry(field="password", value="P@ss1")])
    ])
    assert res["status"] == "updated" and res["uniqueKey"] == "Util-03890"
    [body] = backend.patches("/utils/v1/update")
    assert set(body["testData"][0]["data"]) == {"email", "password"}
    assert "addedElementIds" not in body


async def test_util_not_found(backend):
    [res] = await tools.update_one_or_more_utils(
        [UpdateUtilInput(uniqueKey="Util-00000", userName="ram", fileIds=[])]
    )
    assert res["status"] == "failed" and "not found" in res["error"]


# ------------------------------------------------------- element creation ----

async def test_create_elements_batch_reports_each(backend):
    els = [
        ElementCreationInput(name=n, selector="#x", feature=FEATURE_ID, module="Auth",
                             createdBy="ram")
        for n in ("ok1", "bad", "ok2")
    ]
    res = await tools.create_one_or_more_elements(els)
    assert [r["status"] for r in res] == ["created", "failed", "created"]
    posted = [json.loads(r.content) for r in backend.calls if r.url.path == "/elements/v1"]
    assert all(p["projectId"] == PROJECT_ID for p in posted)


async def test_dependencies_hit_the_right_endpoints(backend):
    await tools.get_util_or_element_dependencies("util", [U1])
    await tools.get_util_or_element_dependencies("element", [E1])
    paths = [r.url.path for r in backend.calls]
    assert f"/utils/v1/dependency/{U1}" in paths
    assert f"/elements/v1/{E1}/test-cases" in paths


async def test_get_test_case_details_parses_steps_and_data(backend):
    [d] = await tools.get_test_case_details([TC_ID])
    assert d["uniqueKey"] == "TC-100"
    assert len(d["testSteps"]) == 12 and "\r" not in d["testSteps"][0]
    assert d["utilIds"] == [U1, U2, U3, U4, U5]
    assert d["testData"][0][f"title_i1_{U3}"]["value"] == UNICODE
    [err] = await tools.get_test_case_details([MISSING])
    assert "error" in err
