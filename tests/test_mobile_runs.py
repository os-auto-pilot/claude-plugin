"""Choosing where to run, and starting Web and Mobile test cases."""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402
import pytest  # noqa: E402

from server import client, tools  # noqa: E402
from server.request_response_model import (  # noqa: E402
    GetMobileAppsInput,
    GetRunLocationsInput,
    RunTestCaseInput,
    StartLocalSetupInput,
)

PROJECT, USER, CASE, ENV, APP, DEVICE = (uuid.uuid4() for _ in range(6))


def _device(**kw):
    return {
        "id": str(DEVICE), "integrationType": "browser-stack", "deviceName": "Pixel 9",
        "platformVersion": "15", "username": "SECRET-user", "accessKey": "SECRET-key",
        "url": "https://SECRET-url", "enableBook": False, "testMode": None, **kw,
    }


@pytest.fixture
def backend(monkeypatch):
    state = {"mode": "Mobile", "devices": [], "device_status": 200, "apps": [],
             "runs": []}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == f"/testcases/v1/get/{CASE}":
            return httpx.Response(200, json={"testMode": state["mode"]})
        if path == "/testcases/v1/run-test-case":
            state["runs"].append(json.loads(request.content))
            return httpx.Response(200, json="ok")
        if path == f"/integration/v1/get-env-users/{USER}/{PROJECT}":
            return httpx.Response(state["device_status"], json=state["devices"])
        assert path == f"/apk-files/v1/apk-files/{PROJECT}"
        return httpx.Response(200, json=state["apps"])

    monkeypatch.setattr(client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return state


async def _places(mode):
    return await tools.get_run_locations(
        GetRunLocationsInput(testMode=mode, userID=USER, projectId=PROJECT)
    )


def _run(**kw):
    return tools.run_test_case(RunTestCaseInput(testCaseId=CASE, userId=USER, envId=ENV, **kw))


async def test_apps_are_newest_first_with_their_os(backend):
    backend["apps"] = [
        {"id": str(APP), "fileName": "old", "extension": "apk", "createdAt": "2026-01-01T00:00:00"},
        {"id": str(uuid.uuid4()), "fileName": "new", "extension": "ipa", "createdAt": "2026-02-01T00:00:00"},
    ]
    apps = await tools.get_mobile_apps(GetMobileAppsInput(projectId=PROJECT))
    assert [(a.fileName, a.os) for a in apps] == [("new", "iOS"), ("old", "Android")]


async def test_this_computer_is_first_and_the_only_recommended_place(backend):
    backend["devices"] = [_device(), _device(testMode="Web", browser="Chrome", browserVersion="latest",
                                             os="Windows", platformVersion="11"),
                          _device(integrationType="sauce-labs", testMode="Mobile")]
    web, mobile = await _places("Web"), await _places("Mobile")
    assert [(p.type, p.platform) for p in web] == [
        ("local", None), ("server", "server,server"), ("browser-stack", f"browser-stack,{DEVICE}")]
    assert web[2].name == "Chrome latest on Windows 11"
    assert [(p.type, p.platform) for p in mobile] == [
        ("local", None), ("browser-stack", f"browser-stack,{DEVICE}"), ("sauce-labs", f"sauce-labs,{DEVICE}")]
    for places in (web, mobile):
        assert [p.recommended for p in places] == [True] + [False] * (len(places) - 1)
        assert "SECRET" not in "".join(p.model_dump_json() for p in places)


async def test_lookup_error_does_not_expose_credentials(backend):
    backend.update(devices=[_device()], device_status=500)
    with pytest.raises(Exception) as exc:
        await _places("Mobile")
    assert "500" in str(exc.value) and "SECRET" not in str(exc.value)


async def test_mobile_run_sends_app_and_device(backend):
    await _run(apkId=APP, platform="local, abc")
    assert backend["runs"][0]["apkId"] == str(APP)
    assert backend["runs"][0]["platform"] == "local,abc"


@pytest.mark.parametrize("kw, missing", [
    ({}, ["apkId", "platform"]),
    ({"apkId": APP}, ["platform"]),
    ({"platform": f"sauce-labs,{DEVICE}"}, ["apkId"]),
])
async def test_incomplete_mobile_run_is_not_started(backend, kw, missing):
    with pytest.raises(ValueError, match="nothing was started") as exc:
        await _run(**kw)
    assert [m for m in ("apkId", "platform") if f"`{m}`" in str(exc.value)] == missing
    assert backend["runs"] == []


async def test_mobile_never_runs_on_the_server(backend):
    with pytest.raises(ValueError, match="nothing was started"):
        await _run(apkId=APP, platform="server,server")
    assert backend["runs"] == []


@pytest.mark.parametrize("kw", [{}, {"platform": f"sauce-labs,{DEVICE}"}])
async def test_web_is_not_started_without_a_place_that_works(backend, kw):
    backend["mode"] = "Web"
    with pytest.raises(ValueError, match="nothing was started"):
        await _run(**kw)
    assert backend["runs"] == []


@pytest.mark.parametrize("platform", ["local,abc", "server,server", f"browser-stack,{DEVICE}"])
async def test_web_runs_where_the_user_chose(backend, platform):
    backend["mode"] = "Web"
    await _run(platform=platform)
    assert backend["runs"][0]["platform"] == platform


@pytest.mark.parametrize("mode", ["API", "Performance"])
async def test_other_modes_run_on_the_server_without_asking(backend, mode):
    backend["mode"] = mode
    await _run()
    assert set(backend["runs"][0]) == {"testCaseId", "browserType", "envId", "platform", "userId"}
    assert backend["runs"][0]["platform"] == "server,server"


def test_mobile_setup_needs_a_device_and_an_app():
    StartLocalSetupInput(testMode="Web")
    with pytest.raises(ValueError, match="deviceId"):
        StartLocalSetupInput(testMode="Mobile", apkId=APP)
