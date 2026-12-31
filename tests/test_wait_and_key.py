"""Waiting for a test case, and behaviour without an API key."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from server import client, tools  # noqa: E402
from server.request_response_model import WaitForCaseExecutionInput  # noqa: E402

CASE = uuid.UUID("3fa85f64-5717-4562-b3fc-2c963f66afa6")


def _row(status, trace="log", image=""):
    return {"status": status, "traceStack": trace, "image": image, "executeTime": "5 ms"}


@pytest.fixture
def backend(monkeypatch):
    """Serve (case status, result rows) in order; the last pair repeats."""
    state = {"polls": [], "sleeps": 0, "now": 0.0}

    async def get_backend(path, params=None):
        if path.startswith("/testcases/v1/get/"):
            state["current"] = (
                state["polls"].pop(0) if len(state["polls"]) > 1 else state["polls"][0]
            )
            return {"status_code": 200, "data": {"status": state["current"][0]}}
        if "/get-testcase-result/" in path:
            return {"status_code": 200, "data": state["current"][1]}
        assert (path, params) == ("/chart/v1/download", {"key": "shot.jpg"})
        return {"status_code": 200, "data": "https://img/shot.jpg"}

    async def sleep(seconds):
        state["sleeps"] += 1
        state["now"] += seconds

    monkeypatch.setattr(client, "get_backend", get_backend)
    monkeypatch.setattr(tools.asyncio, "sleep", sleep)
    monkeypatch.setattr(tools.time, "monotonic", lambda: state["now"])
    return state


async def _wait():
    return await tools.wait_for_test_execution_completion(
        WaitForCaseExecutionInput(testCaseId=CASE)
    )


async def test_waits_until_passed(backend):
    backend["polls"] = [
        ("In Progress", []),
        ("In Progress", [_row("In Progress", "")]),
        ("Completed", [_row("In Progress", ""), _row("Pass", "all good")]),
    ]
    out = await _wait()
    assert (out.status, out.traceStack, backend["sleeps"]) == ("Pass", "all good", 2)


async def test_failure_includes_trace_and_screenshot(backend):
    backend["polls"] = [("Fail", [_row("Fail", "boom", "shot.jpg")])]
    out = await _wait()
    assert (out.status, out.traceStack, out.imageUrl) == ("Fail", "boom", "https://img/shot.jpg")


async def test_data_driven_case_waits_for_all_rows_and_reports_the_failure(backend):
    backend["polls"] = [
        ("In Progress", [_row("Pass")]),
        ("Completed", [_row("Pass"), _row("Fail", "row 2"), _row("Pass")]),
    ]
    out = await _wait()
    assert (out.status, out.traceStack) == ("Fail", "row 2")


@pytest.mark.parametrize("rows", [[], [_row("In Progress", "")]])
async def test_stopped_case_is_aborted(backend, rows):
    backend["polls"] = [("Aborted", rows)]
    out = await _wait()
    assert out.status == "Aborted" and "stopped" in out.message
    assert backend["sleeps"] == 0


async def test_crash_without_results_is_a_failure_with_a_reason(backend):
    backend["polls"] = [("Fail", [])]
    out = await _wait()
    assert out.status == "Fail" and "setup problem" in out.message


async def test_finished_without_results_is_an_error_not_a_verdict(backend):
    backend["polls"] = [("Completed", [])]
    with pytest.raises(RuntimeError, match="unknown"):
        await _wait()


async def test_case_that_never_started_is_an_error_straight_away(backend):
    backend["polls"] = [("New", [])]
    with pytest.raises(RuntimeError, match="not running"):
        await _wait()
    assert backend["sleeps"] == 0


async def test_long_run_returns_in_progress_instead_of_failing(backend):
    backend["polls"] = [("In Progress", [])]
    out = await _wait()
    assert out.status == "In Progress"
    assert backend["now"] <= tools.WAIT_BUDGET_SECONDS


async def test_no_key_sends_nothing_and_explains(monkeypatch):
    monkeypatch.setattr(client, "API_KEY", "")
    monkeypatch.setattr(client, "_client", None)
    with pytest.raises(RuntimeError, match="No Oniesoft API key"):
        await client.get_backend("/anything")


def test_there_is_no_built_in_key():
    env = {k: v for k, v in os.environ.items() if k != "PLATFORM_API_KEY"}
    out = subprocess.run(
        [sys.executable, "-c", "from server import client; print(repr(client.API_KEY))"],
        cwd=ROOT, env=env, capture_output=True, text=True, check=True,
    )
    assert out.stdout.strip() == "''"
