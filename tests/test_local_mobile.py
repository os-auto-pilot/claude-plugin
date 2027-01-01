"""Local device setup. Every external command is faked: nothing is started or downloaded."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from server import client, local_mobile as lm  # noqa: E402

APP = {"os": "Android", "packageName": "com.demo", "bundleId": None}
PHONE = {"id": "R5CT", "name": "Pixel 8", "os": "Android", "osVersion": "14",
         "kind": "phone", "state": "running"}


@pytest.fixture
def mac(monkeypatch, tmp_path):
    """A computer with one phone and everything installed; tests take things away."""
    folder = tmp_path / "tunnel-client"
    (folder / "node_modules" / "ws").mkdir(parents=True)
    (folder / "node_modules" / "playwright").mkdir()
    (folder / "tunnel_client.js").write_text("")
    (folder / "package.json").write_text("{}")
    w = {
        "devices": [dict(PHONE)], "drivers": {"uiautomator2"}, "appium": False, "agent": None,
        "installed": True, "browser": True, "runs": [], "spawned": [], "killed": [], "folder": folder,
        "commands": {},
    }

    def run(cmd, **kw):
        w["runs"].append([str(c) for c in cmd])
        if "clone" in cmd:
            return w.get("clone", (0, ""))
        if "-e" in cmd:
            return (0 if w["browser"] else 1), ""
        if "cli.js" in str(cmd[1]):
            w["browser"] = True
        return 0, "Success"

    class Proc:
        def __init__(self, pid):
            self.pid = pid

        def poll(self):
            return None

    def spawn(name, cmd, marker, env, cwd=None, **extra):
        w["spawned"].append((name, [str(c) for c in cmd], env))
        pid = 100 + len(w["spawned"])
        w["commands"][pid] = marker
        lm._remember(name, {"pid": pid, "marker": marker, **extra})
        if name == "appium":
            w["appium"] = True
        if name == "tunnel":
            w["agent"] = {"id": "abc", "tunnelConnected": True}
        return Proc(pid)

    def kill(entry):
        w["killed"].append(entry["pid"])
        w["commands"].pop(entry["pid"], None)

    monkeypatch.setattr(client, "_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(client, "_read_shared_config", lambda: {})
    monkeypatch.setattr(client, "API_KEY", "oni_secret")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setenv("PLATFORM_API_KEY", "oni_secret")
    monkeypatch.delenv("AUTOPILOT_API_KEY", raising=False)
    monkeypatch.setattr(lm.Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(lm.time, "sleep", lambda s: None)
    monkeypatch.setattr(lm, "run", run)
    monkeypatch.setattr(lm, "find", lambda name: f"/bin/{name}")
    monkeypatch.setattr(lm, "_java_home", lambda: "/java")
    monkeypatch.setattr(lm, "_node_problem", lambda: None)
    monkeypatch.setattr(lm, "_spawn", spawn)
    monkeypatch.setattr(lm, "_kill", kill)
    monkeypatch.setattr(lm, "_command_of", lambda pid: w["commands"].get(pid, ""))
    monkeypatch.setattr(lm, "list_devices", lambda: ([dict(d) for d in w["devices"]], []))
    monkeypatch.setattr(lm, "_boot", lambda d: d)
    monkeypatch.setattr(lm, "app_installed", lambda d, a: w["installed"])
    monkeypatch.setattr(lm, "appium_running", lambda: w["appium"])
    monkeypatch.setattr(lm, "appium_drivers", lambda: w["drivers"])
    monkeypatch.setattr(lm, "client_agent", lambda: w["agent"])
    return w


def test_everything_present_gets_ready_without_downloads(mac):
    out = lm.start("R5CT", APP)
    assert (out["status"], out["platform"]) == ("ready", "local,abc")
    assert [s[0] for s in mac["spawned"]] == ["appium", "tunnel"]
    config = json.loads((Path(client._DATA_DIR) / "local_mobile/appium.config.json").read_text())
    assert config["server"]["default-capabilities"] == {"appium:udid": "R5CT"}


def test_nothing_happens_before_downloads_are_confirmed(mac):
    (mac["folder"] / "tunnel_client.js").unlink()
    mac["drivers"] = set()
    out = lm.start("R5CT", APP)
    assert out["status"] == "needs_confirmation"
    assert [d["name"] for d in out["downloads"]] == ["tunnel-client", "appium-driver"]
    assert mac["spawned"] == [] and mac["runs"] == []

    # Agreeing to one is not agreeing to the other.
    out = lm.start("R5CT", APP, confirmed=["appium-driver"])
    assert [d["name"] for d in out["downloads"]] == ["tunnel-client"]
    assert mac["runs"] == []


def test_confirmed_driver_is_installed(mac):
    mac["drivers"] = set()
    assert lm.start("R5CT", APP, confirmed=["appium-driver"])["status"] == "ready"
    assert ["/bin/appium", "driver", "install", "uiautomator2"] in mac["runs"]


def test_failed_clone_points_to_the_zip(mac):
    (mac["folder"] / "tunnel_client.js").unlink()
    mac["clone"] = (128, "Authentication failed")
    out = lm.start("R5CT", APP, confirmed=["tunnel-client"])
    assert out["status"] == "failed" and "Local Browser Client" in out["message"]
    assert mac["spawned"] == []


def test_only_the_tunnel_client_gets_the_key_and_never_on_its_command_line(mac):
    lm.start("R5CT", APP)
    (_, _, appium_env), (_, tunnel_cmd, tunnel_env) = mac["spawned"]
    assert "oni_secret" not in appium_env.values()
    assert tunnel_env["AUTOPILOT_API_KEY"] == "oni_secret"
    assert "oni_secret" not in " ".join(tunnel_cmd)


def test_a_key_in_the_clients_own_env_file_is_kept(mac):
    (mac["folder"] / ".env").write_text("AUTOPILOT_API_KEY=own\n")
    lm.start("R5CT", APP)
    assert "AUTOPILOT_API_KEY" not in mac["spawned"][1][2]


def test_missing_app_stops_before_appium(mac):
    mac["installed"] = False
    out = lm.start("R5CT", APP)
    assert out["status"] == "needs_app" and "com.demo" in out["message"]
    assert mac["spawned"] == []


def test_app_for_the_other_system_is_refused(mac):
    assert "The app is for iOS" in lm.start("R5CT", {**APP, "os": "iOS"})["message"]


def test_wrong_app_file_is_refused(mac, tmp_path):
    ipa = tmp_path / "x.ipa"
    ipa.write_text("")
    assert "needs a .apk file" in lm.start("R5CT", APP, app_path=str(ipa))["message"]


def test_choosing_another_device_restarts_only_our_appium(mac):
    mac["devices"].append({**PHONE, "id": "OTHER"})
    lm.start("R5CT", APP)
    lm.start("OTHER", APP)
    assert mac["killed"] == [101]
    assert [s[0] for s in mac["spawned"]] == ["appium", "tunnel", "appium"]


def test_the_users_own_appium_and_tunnel_are_used_and_never_stopped(mac):
    mac.update(appium=True, agent={"id": "mine", "tunnelConnected": True})
    out = lm.start("R5CT", APP)
    assert out["platform"] == "local,mine" and mac["spawned"] == []
    assert lm.stop() == [] and mac["killed"] == []


def test_stop_ends_what_was_started(mac):
    lm.start("R5CT", APP)
    assert lm.stop() == ["tunnel client", "Appium"]
    assert mac["killed"] == [102, 101]
    assert lm.stop() == []


def test_stop_ignores_a_reused_process_id(mac):
    lm.start("R5CT", APP)
    mac["commands"] = {101: "someone else", 102: "someone else"}
    assert lm.stop() == [] and mac["killed"] == []


def test_android_list_merges_running_emulator_with_its_avd(monkeypatch):
    replies = {
        "devices": "List of devices attached\nemulator-5554 device model:sdk_gphone\nR5CT unauthorized usb:1\n",
        "name": "Pixel_A\nOK\n", "ro.build.version.release": "15\n",
        "-list-avds": "INFO    | Storing crashdata in: /tmp/x\nPixel_A\nPixel_B\n",
    }
    monkeypatch.setattr(lm, "find", lambda n: n)
    monkeypatch.setattr(lm, "run", lambda cmd, **kw: (0, next(v for k, v in replies.items() if k in cmd)))
    assert [(d["id"], d["name"], d["state"]) for d in lm.android_devices()] == [
        ("emulator-5554", "Pixel_A", "running"), ("R5CT", "R5CT", "unauthorized"),
        ("avd:Pixel_B", "Pixel_B", "off"),
    ]


@pytest.mark.parametrize("broken", [None, "sys.boot_completed", "settings", "pm"])
def test_android_is_ready_only_when_its_services_answer(monkeypatch, broken):
    good = {"sys.boot_completed": (0, "1\n"), "settings": (0, "x"), "pm": (0, "package:/x.apk")}

    def adb(serial, *args, **kw):
        key = next(k for k in good if k in args)
        return (20, "cmd: Can't find service") if key == broken else good[key]

    monkeypatch.setattr(lm, "_adb", adb)
    assert lm._android_ready("emulator-5554") is (broken is None)


def test_android_device_that_just_went_away_is_offline(monkeypatch):
    def run(cmd, **kw):
        if "devices" in cmd:
            return 0, "emulator-5554 device model:sdk\n"
        return (0, "") if "-list-avds" in cmd else (1, "adb: device offline")

    monkeypatch.setattr(lm, "find", lambda n: n)
    monkeypatch.setattr(lm, "run", run)
    (device,) = lm.android_devices()
    assert (device["state"], device["osVersion"]) == ("offline", None)


def test_ios_list_has_iphones_and_simulators_but_no_watches(monkeypatch, tmp_path):
    monkeypatch.setattr(client, "_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(lm, "_has_xcode", lambda: True)
    rt = "com.apple.CoreSimulator.SimRuntime."

    def run(cmd, **kw):
        if "simctl" in cmd:
            return 0, json.dumps({"devices": {
                rt + "iOS-18-2": [{"udid": "S1", "name": "iPhone 16", "state": "Shutdown"}],
                rt + "watchOS-11-0": [{"udid": "W1", "name": "Watch", "state": "Shutdown"}]}})
        Path(cmd[-1]).write_text(json.dumps({"result": {"devices": [
            {"hardwareProperties": {"platform": "iOS", "udid": "P1"},
             "deviceProperties": {"name": "My iPhone", "osVersionNumber": "18.3"}}]}}))
        return 0, ""

    monkeypatch.setattr(lm, "run", run)
    assert [(d["id"], d["osVersion"], d["kind"], d["state"]) for d in lm.ios_devices()] == [
        ("S1", "18.2", "simulator", "off"), ("P1", "18.3", "phone", "running")]


def test_no_ios_outside_a_mac(monkeypatch):
    monkeypatch.setattr(lm, "_os_name", lambda: "Windows")
    monkeypatch.setattr(lm, "run", lambda *a, **k: pytest.fail("should not run anything"))
    assert lm.ios_devices() == []


# ------------------------------------------------------------------------ web ----
def test_web_needs_no_device_java_or_driver(mac, monkeypatch):
    monkeypatch.setattr(lm, "list_devices", lambda: pytest.fail("should not look for devices"))
    monkeypatch.setattr(lm, "_java_home", lambda: None)
    mac["drivers"] = set()
    out = lm.start_web()
    assert (out["status"], out["platform"]) == ("ready", "local,abc")
    assert [s[0] for s in mac["spawned"]] == ["appium", "tunnel"]
    config = json.loads((Path(client._DATA_DIR) / "local_mobile/appium.config.json").read_text())
    assert "default-capabilities" not in config["server"]


@pytest.mark.parametrize("browser, name", [("Chrome", "chromium"), ("Firefox", "firefox"), ("Safari", "webkit")])
def test_web_browser_is_installed_only_after_a_yes(mac, browser, name):
    mac["browser"] = False
    out = lm.start_web(browser)
    assert [d["name"] for d in out["downloads"]] == ["browser"]
    assert mac["spawned"] == [] and not any("install" in c for c in mac["runs"])
    assert lm.start_web(browser, confirmed=["browser"])["status"] == "ready"
    assert [c[2:] for c in mac["runs"] if "install" in c] == [["install", name]]


def test_new_user_is_asked_about_all_web_downloads_at_once(mac):
    (mac["folder"] / "tunnel_client.js").unlink()
    assert [d["name"] for d in lm.check_web()["downloadsNeeded"]] == ["tunnel-client", "browser"]
    assert [d["name"] for d in lm.start_web()["downloads"]] == ["tunnel-client", "browser"]


def test_web_keeps_a_mobile_appium_and_mobile_then_pins_its_device(mac):
    lm.start("R5CT", APP)
    lm.start_web()
    assert mac["killed"] == []
    lm.stop()
    mac.update(killed=[], spawned=[], appium=False, agent=None)
    lm.start_web()
    lm.start("R5CT", APP)
    assert [s[0] for s in mac["spawned"]] == ["appium", "tunnel", "appium"]
