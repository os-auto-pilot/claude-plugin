"""Choosing an app and device, and starting Mobile test cases."""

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
    GetMobileDevicesInput,
    RunTestCaseInput,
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
    state = {"mode": "Mobile", "devices": [], "device_status": 200, "apps": [], "local": None,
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

    async def local():
        return state["local"]

    monkeypatch.setattr(client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(client, "get_local_agent", local)
    return state


async def _devices():
    return await tools.get_mobile_devices_assigned_to_user(
        GetMobileDevicesInput(userID=USER, projectId=PROJECT)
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


async def test_devices_skip_web_browsers_and_never_expose_credentials(backend):
    backend["devices"] = [_device(), _device(testMode="Web"), _device(integrationType="sauce-labs", testMode="Mobile")]
    devices = await _devices()
    assert [d.platform for d in devices] == [f"browser-stack,{DEVICE}", f"sauce-labs,{DEVICE}"]
    assert "SECRET" not in "".join(d.model_dump_json() for d in devices)


async def test_device_lookup_error_does_not_expose_credentials(backend):
    backend.update(devices=[_device()], device_status=500)
    with pytest.raises(Exception) as exc:
        await _devices()
    assert "500" in str(exc.value) and "SECRET" not in str(exc.value)


@pytest.mark.parametrize("local, shown", [
    ({"id": "abc", "tunnelConnected": True}, True),
    ({"id": "abc"}, True),  # older tunnel client
    ({"id": "abc", "tunnelConnected": False}, False),
    (None, False),
])
async def test_this_computer_is_listed_only_when_its_tunnel_is_up(backend, local, shown):
    backend["local"] = local
    assert [d.platform for d in await _devices()] == (["local,abc"] if shown else [])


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


@pytest.mark.parametrize("mode", ["Web", "API", "Performance"])
async def test_other_modes_run_as_before(backend, mode):
    backend["mode"] = mode
    await _run()
    assert set(backend["runs"][0]) == {"testCaseId", "browserType", "envId", "platform", "userId"}
    assert backend["runs"][0]["platform"] == "server,server"


async def test_local_agent_is_asked_without_the_api_key(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"id": "abc"})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        client.httpx, "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )
    assert await client.get_local_agent() == {"id": "abc"}
    assert seen[0].url.host == "localhost" and "x-api-key" not in seen[0].headers
