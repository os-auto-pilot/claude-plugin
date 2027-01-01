"""Get this computer ready to run Web and Mobile test cases.

A local mobile run needs four things here: a running device, the app installed on it,
Appium, and the Oniesoft tunnel client. A local web run needs the tunnel client, a Playwright
browser for it to open, and Appium: the execution agent refuses any local run without it.
``check`` and ``check_web`` only look. ``start`` and ``start_web`` fill the gaps and can be
repeated safely. ``stop`` ends only what they began.

Nothing is downloaded unless the caller lists it in ``confirmed``. Everything blocks, so
the MCP tools call this module from a worker thread.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, TypeGuard

from . import client

TUNNEL_REPO = "https://bitbucket.org/onie-soft/tunnel-client.git"
APPIUM_URL = "http://127.0.0.1:4723"
DRIVERS = {"Android": "uiautomator2", "iOS": "xcuitest"}
MIN_NODE = (20, 12)

BOOT_WAIT = 120
DOWNLOAD_TIMEOUT = 300

DOWNLOADS = {
    "tunnel-client": "the Oniesoft tunnel client (from Bitbucket) and its npm packages",
    "appium": "Appium, which every local run needs (from npm)",
    "appium-driver": "Appium's driver for this type of device (from npm)",
    "browser": "the browser the tunnel client opens (from Playwright, a few hundred MB)",
}

# Edge uses the installed Microsoft Edge; the tunnel client falls back to Chromium.
PLAYWRIGHT_BROWSERS = {"Chrome": "chromium", "Edge": "chromium", "Firefox": "firefox", "Safari": "webkit"}


class SetupError(Exception):
    """Something the user has to sort out; the message says what."""


# ------------------------------------------------------------------ basics ----
def _data_dir() -> Path:
    path = Path(client._DATA_DIR) / "local_mobile"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _os_name() -> str:
    return platform.system()  # Darwin / Windows / Linux


def android_home() -> str | None:
    home = Path.home()
    candidates = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT")]
    candidates.append(
        {
            "Darwin": str(home / "Library/Android/sdk"),
            "Windows": os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk"),
        }.get(_os_name(), str(home / "Android/Sdk"))
    )
    return next((c for c in candidates if c and os.path.isdir(c)), None)


def _java_home() -> str | None:
    if os.environ.get("JAVA_HOME"):
        return os.environ["JAVA_HOME"]
    if _os_name() == "Darwin":
        rc, out = run(["/usr/libexec/java_home"], base_env=True)
        if rc == 0 and out.strip():
            return out.strip().splitlines()[-1]
        studio = "/Applications/Android Studio.app/Contents/jbr/Contents/Home"
        return studio if os.path.isdir(studio) else None
    java = shutil.which("java")
    return str(Path(java).resolve().parent.parent) if java else None


def _path() -> str:
    """PATH plus the usual install folders: desktop apps start us with a minimal one."""
    extra = []
    if _os_name() != "Windows":
        extra = ["/usr/local/bin", "/opt/homebrew/bin"]
    sdk = android_home()
    if sdk:
        extra += [os.path.join(sdk, "platform-tools"), os.path.join(sdk, "emulator")]
    return os.pathsep.join([os.environ.get("PATH", ""), *extra])


def _env(**extra: str) -> dict[str, str]:
    env = {**os.environ, "PATH": _path()}
    # Only the tunnel client gets the key, and it is passed there explicitly.
    env.pop("PLATFORM_API_KEY", None)
    sdk = android_home()
    if sdk:
        env["ANDROID_HOME"] = sdk
    java = _java_home()
    if java:
        env["JAVA_HOME"] = java
    env.update(extra)
    return env


def find(name: str) -> str | None:
    return shutil.which(name, path=_path())


def run(
    cmd: list[str], timeout: float = 20, cwd: str | None = None,
    env: dict[str, str] | None = None, base_env: bool = False,
) -> tuple[int, str]:
    """Run a command to the end. Never raises; stdin is closed because ours is the MCP pipe."""
    try:
        done = subprocess.run(
            cmd, cwd=cwd, env=None if base_env else (env or _env()),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, text=True, encoding="utf-8", errors="replace",
        )
        return done.returncode, done.stdout or ""
    except subprocess.TimeoutExpired:
        return 124, f"Timed out after {timeout:.0f}s"
    except OSError as e:
        return 127, str(e)


def _http_json(url: str) -> dict[str, Any] | None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=2) as resp:
            data = json.loads(resp.read())
    except (urllib.error.URLError, OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _tail(text: str, chars: int = 600) -> str:
    if client.API_KEY:
        text = text.replace(client.API_KEY, "<hidden>")
    return text.strip()[-chars:]


# -------------------------------------------------- processes we started ----
def _state_file() -> Path:
    return _data_dir() / "started.json"


def _state() -> dict[str, Any]:
    try:
        return json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _remember(name: str, entry: Any) -> None:
    state = _state()
    if entry is None:
        state.pop(name, None)
    else:
        state[name] = entry
    _state_file().write_text(json.dumps(state), encoding="utf-8")


def _command_of(pid: int) -> str:
    if _os_name() == "Windows":
        script = f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"
        return run(["powershell", "-NoProfile", "-Command", script])[1]
    return run(["ps", "-p", str(int(pid)), "-o", "command="])[1]


def _is_ours(entry: dict[str, Any] | None) -> TypeGuard[dict[str, Any]]:
    """True if the recorded process still runs. Checks the command: PIDs get reused."""
    return bool(entry and entry.get("pid") and entry["marker"] in _command_of(entry["pid"]))


def _spawn(name: str, cmd: list[str], marker: str, env: dict[str, str], cwd: str | None = None,
           **extra: Any) -> subprocess.Popen[Any]:
    """Start a process that outlives this server, logging to <data>/local_mobile/<name>.log."""
    detach: dict[str, Any] = (
        {"creationflags": 0x00000008 | 0x00000200}  # DETACHED_PROCESS | NEW_PROCESS_GROUP
        if _os_name() == "Windows"
        else {"start_new_session": True}
    )
    with open(_data_dir() / f"{name}.log", "w", encoding="utf-8") as log:
        proc = subprocess.Popen(
            cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=log,
            stderr=subprocess.STDOUT, **detach,
        )
    _remember(name, {"pid": proc.pid, "marker": marker, **extra})
    return proc


def _log_tail(name: str) -> str:
    try:
        return _tail((_data_dir() / f"{name}.log").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return ""


def _kill(entry: dict[str, Any]) -> None:
    pid = int(entry["pid"])
    if _os_name() == "Windows":
        run(["taskkill", "/PID", str(pid), "/T", "/F"])
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and _is_ours(entry):
        time.sleep(0.3)


# ----------------------------------------------------------------- devices ----
def _adb(serial: str, *args: str, timeout: float = 20) -> tuple[int, str]:
    return run([find("adb") or "adb", "-s", serial, *args], timeout=timeout)


def android_devices() -> list[dict[str, Any]]:
    """Connected phones, running emulators, and emulators that exist but are off."""
    devices, running_avds = [], set()
    adb = find("adb")
    if adb:
        _, out = run([adb, "devices", "-l"])
        for line in out.splitlines():
            m = re.match(r"^(\S+)\s+(device|offline|unauthorized)\b(.*)$", line)
            if not m:
                continue
            serial, state, rest = m.groups()
            emulator = serial.startswith("emulator-")
            model = re.search(r"model:(\S+)", rest)
            name = model.group(1).replace("_", " ") if model else serial
            if emulator and state == "device":
                rc, avd = _adb(serial, "emu", "avd", "name")
                if rc == 0 and avd.strip():
                    name = avd.strip().splitlines()[0]
                    running_avds.add(name)
            version = None
            if state == "device":
                rc, version = _adb(serial, "shell", "getprop", "ro.build.version.release")
                if rc != 0:  # adb still lists a device for a moment after it goes away
                    state, version = "offline", None
            devices.append({
                "id": serial, "name": name, "os": "Android", "osVersion": (version or "").strip() or None,
                "kind": "emulator" if emulator else "phone",
                "state": "running" if state == "device" else state,
            })
    emulator_cmd = find("emulator")
    if emulator_cmd:
        rc, out = run([emulator_cmd, "-list-avds"])
        for name in out.splitlines() if rc == 0 else []:
            name = name.strip()
            # The emulator mixes log lines into this list; AVD names have no spaces.
            if re.fullmatch(r"[A-Za-z0-9._-]+", name) and name not in running_avds:
                devices.append({
                    "id": f"avd:{name}", "name": name, "os": "Android", "osVersion": None,
                    "kind": "emulator", "state": "off",
                })
    return devices


def _has_xcode() -> bool:
    # The Command Line Tools alone have no simulators.
    return _os_name() == "Darwin" and run(["xcrun", "--find", "simctl"])[0] == 0


def ios_devices() -> list[dict[str, Any]]:
    if not _has_xcode():
        return []
    devices = []
    rc, out = run(["xcrun", "simctl", "list", "devices", "available", "--json"], timeout=40)
    try:
        runtimes = json.loads(out)["devices"] if rc == 0 else {}
    except (ValueError, KeyError):
        runtimes = {}
    for runtime, sims in runtimes.items():
        m = re.search(r"\.iOS-([\d-]+)$", runtime)
        if not m:
            continue
        for sim in sims:
            devices.append({
                "id": sim["udid"], "name": sim["name"], "os": "iOS",
                "osVersion": m.group(1).replace("-", "."), "kind": "simulator",
                "state": "running" if sim.get("state") == "Booted" else "off",
            })
    target = _data_dir() / "iphones.json"
    rc, _ = run(["xcrun", "devicectl", "list", "devices", "--json-output", str(target)], timeout=30)
    try:
        phones = json.loads(target.read_text(encoding="utf-8"))["result"]["devices"] if rc == 0 else []
    except (OSError, ValueError, KeyError):
        phones = []
    for phone in phones:
        hw, props = phone.get("hardwareProperties", {}), phone.get("deviceProperties", {})
        if hw.get("platform") != "iOS" or not hw.get("udid"):
            continue
        connected = phone.get("connectionProperties", {}).get("tunnelState") != "unavailable"
        devices.append({
            "id": hw["udid"], "name": props.get("name") or "iPhone", "os": "iOS",
            "osVersion": props.get("osVersionNumber"), "kind": "phone",
            "state": "running" if connected else "offline",
        })
    return devices


def list_devices() -> tuple[list[dict[str, Any]], list[str]]:
    """All local devices, plus why a platform has none."""
    notes = []
    android, ios = android_devices(), ios_devices()
    if not android_home():
        notes.append("Android: the Android SDK was not found. Install Android Studio.")
    elif not android:
        notes.append(
            "Android: no phone is connected and no emulator exists. Create one in Android "
            "Studio > Device Manager, or connect a phone with USB debugging turned on."
        )
    if _os_name() != "Darwin":
        notes.append("iOS: only possible on a Mac.")
    elif not _has_xcode():
        notes.append("iOS: Xcode is not installed or not selected; the Command Line Tools are not enough.")
    elif not ios:
        notes.append("iOS: no simulator exists. Add one in Xcode > Settings > Components.")
    return android + ios, notes


# ------------------------------------------------------------ app on device ----
def app_installed(device: dict[str, Any], app: dict[str, Any]) -> bool | None:
    """Whether the app is on a running device; None if that can't be told."""
    if device["os"] == "Android":
        if not app.get("packageName"):
            return None
        rc, out = _adb(device["id"], "shell", "pm", "path", app["packageName"])
        return rc == 0 and "package:" in out
    if not app.get("bundleId") or device["kind"] != "simulator":
        return None
    return run(["xcrun", "simctl", "get_app_container", device["id"], app["bundleId"]])[0] == 0


def _install_app(device: dict[str, Any], app_path: str) -> None:
    path = Path(app_path).expanduser()
    if not path.exists():
        raise SetupError(f"There is no app file at {path}.")
    wanted = ".apk" if device["os"] == "Android" else ".app"
    if path.suffix.lower() != wanted:
        raise SetupError(f"{device['name']} needs a {wanted} file, not {path.name}.")
    if device["os"] == "Android":
        rc, out = _adb(device["id"], "install", "-r", str(path), timeout=180)
        failed = rc != 0 or "Failure" in out
    else:
        rc, out = run(["xcrun", "simctl", "install", device["id"], str(path)], timeout=180)
        failed = rc != 0
    if failed:
        raise SetupError(f"Installing {path.name} failed: {_tail(out, 300)}")


# --------------------------------------------------------- appium and tunnel ----
def appium_cmd() -> str | None:
    local = _data_dir() / "appium" / "node_modules" / ".bin"
    return find("appium") or shutil.which("appium", path=str(local))


def appium_running() -> bool:
    return _http_json(f"{APPIUM_URL}/status") is not None


def appium_drivers() -> set[str]:
    cmd = appium_cmd()
    if not cmd:
        return set()
    # stderr is mixed in, so take the JSON object out of the output.
    out = run([cmd, "driver", "list", "--installed", "--json"], timeout=40)[1]
    m = re.search(r"\{.*\}", out, re.S)
    try:
        return set(json.loads(m.group(0))) if m else set()
    except ValueError:
        return set()


def _is_tunnel_client(path: Path) -> bool:
    return (path / "tunnel_client.js").is_file() and (path / "package.json").is_file()


def tunnel_client_dir(given: str | None = None) -> Path | None:
    if given:
        path = Path(given).expanduser().resolve()
        if not _is_tunnel_client(path):
            raise SetupError(f"{path} does not contain tunnel_client.js and package.json.")
        return path
    candidates = [_state().get("tunnel_dir")]
    project = os.environ.get("CLAUDE_PROJECT_DIR") or client._read_shared_config().get("workspaceDir")
    if project:
        candidates += [project, Path(project) / "tunnel-client", Path(project).parent / "tunnel-client"]
    candidates += [Path.home() / "tunnel-client", _data_dir() / "tunnel-client"]
    return next((Path(c) for c in candidates if c and _is_tunnel_client(Path(c))), None)


def _node_problem() -> str | None:
    node = find("node")
    m = re.match(r"v(\d+)\.(\d+)", run([node, "--version"])[1]) if node else None
    if m and tuple(map(int, m.groups())) >= MIN_NODE and find("npm"):
        return None
    return "Node.js 20.12 or newer (with npm) is needed. Install the LTS version from https://nodejs.org."


def _clone_tunnel_client() -> Path:
    target = _data_dir() / "tunnel-client"
    if not find("git"):
        raise SetupError(f"Git is not installed, so the tunnel client can't be downloaded. {_ZIP_HELP}")
    partial = _data_dir() / "tunnel-client.partial"
    shutil.rmtree(partial, ignore_errors=True)
    # Never wait for a login prompt nobody can see.
    env = _env(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    rc, out = run(["git", "clone", "--depth", "1", TUNNEL_REPO, str(partial)],
                  timeout=DOWNLOAD_TIMEOUT, env=env)
    if rc != 0 or not _is_tunnel_client(partial):
        shutil.rmtree(partial, ignore_errors=True)
        raise SetupError(
            f"Downloading the tunnel client from Bitbucket failed; this computer's Git login "
            f"may not have access to it. {_ZIP_HELP} Git said: {_tail(out, 250)}"
        )
    shutil.rmtree(target, ignore_errors=True)
    partial.rename(target)
    return target


_ZIP_HELP = (
    "Alternatively, download 'Local Browser Client' from the Oniesoft web app (Info > "
    "Downloads), extract it, and pass its folder as `tunnelClientPath`."
)


def _npm(args: list[str], what: str, cwd: str | None = None) -> None:
    rc, out = run([find("npm") or "npm", *args], timeout=DOWNLOAD_TIMEOUT, cwd=cwd)
    if rc != 0:
        raise SetupError(f"Installing {what} failed: {_tail(out)}")


def _has_browser(folder: Path | None, browser: str) -> bool:
    """Whether the Playwright version in this tunnel client has its browser."""
    if folder is None or not (folder / "node_modules" / "playwright").is_dir():
        return False
    script = (
        f"const p = require('playwright').{PLAYWRIGHT_BROWSERS[browser]}.executablePath();"
        "process.exit(require('fs').existsSync(p) ? 0 : 1)"
    )
    return run([find("node") or "node", "-e", script], cwd=str(folder))[0] == 0


def needed_downloads(
    device_os: str | None, tunnel_path: str | None = None, browser: str = "Chrome"
) -> list[str]:
    """What a run still needs. ``device_os`` None means a web run in ``browser``."""
    needed = []
    if client_agent() is None:
        folder = tunnel_client_dir(tunnel_path)
        if folder is None or not (folder / "node_modules" / "ws").is_dir():
            needed.append("tunnel-client")
    if not appium_cmd():
        # An Appium started some other way can still be running; its drivers can't be read.
        if not appium_running():
            needed += ["appium", "appium-driver"] if device_os else ["appium"]
    elif device_os and DRIVERS[device_os] not in appium_drivers():
        needed.append("appium-driver")
    if device_os is None:
        folder = tunnel_client_dir(tunnel_path)
        # A client running from a folder we can't find has to be trusted.
        if (folder or "tunnel-client" in needed) and not _has_browser(folder, browser):
            needed.append("browser")
    return needed


def client_agent() -> dict[str, Any] | None:
    """The tunnel client's own answer about itself, if one is running."""
    data = _http_json(client.LOCAL_AGENT_URL)
    return data if data and data.get("id") else None


# ------------------------------------------------------------------- steps ----
def _android_ready(serial: str) -> bool:
    """Booted, and the services Appium needs first actually answer."""
    return (
        _adb(serial, "shell", "getprop", "sys.boot_completed")[1].strip() == "1"
        and _adb(serial, "shell", "settings", "get", "global", "device_name")[0] == 0
        and "package:" in _adb(serial, "shell", "pm", "path", "android")[1]
    )


def _boot(device: dict[str, Any]) -> dict[str, Any] | None:
    """Return the running device, or None if it needs more time."""
    if device["state"] in ("unauthorized", "offline"):
        raise SetupError(
            f"{device['name']} is {device['state']}. Unlock it, check the cable, and accept the "
            "'Allow USB debugging' or 'Trust this computer' prompt on the phone."
        )
    if device["os"] == "iOS":
        if device["state"] == "off":
            rc, out = run(["xcrun", "simctl", "boot", device["id"]], timeout=60)
            if rc != 0:
                raise SetupError(f"Starting {device['name']} failed: {_tail(out, 300)}")
            _remember("simulator", {"udid": device["id"], "name": device["name"]})
            run(["open", "-a", "Simulator"])
        rc, _ = (0, "") if device["kind"] == "phone" else run(
            ["xcrun", "simctl", "bootstatus", device["id"]], timeout=BOOT_WAIT)
        return {**device, "state": "running"} if rc == 0 else None

    started = None
    ours = _state().get("emulator")
    if device["state"] == "off" and not (_is_ours(ours) and ours["avd"] == device["name"]):
        # -no-snapshot: a restored snapshot reports "boot completed" at once, and Android may
        # still restart right after. It also leaves the user's saved state alone.
        started = _spawn("emulator",
                         [find("emulator") or "emulator", "-avd", device["name"], "-no-snapshot"],
                         marker=device["name"], env=_env(), avd=device["name"])
    deadline = time.monotonic() + BOOT_WAIT
    while True:
        now = next((d for d in android_devices() if d["state"] == "running"
                    and d["id" if device["state"] == "running" else "name"]
                    == device["id" if device["state"] == "running" else "name"]), None)
        if now and _android_ready(now["id"]):
            return now
        if started and started.poll() not in (None, 0):
            _remember("emulator", None)
            raise SetupError(f"The emulator stopped while starting: {_log_tail('emulator')}")
        if time.monotonic() > deadline:
            return None
        time.sleep(2)


def _start_appium(device: dict[str, Any] | None) -> str:
    """Start Appium for this device, or for a web run, which only needs it to answer."""
    entry = _state().get("appium")
    if appium_running():
        if device is None:
            return "Appium is running."
        if not _is_ours(entry):
            return (
                "Appium was already running and is used as it is. If it was started before its "
                "driver was installed, or picks the wrong device, stop it and run this again."
            )
        if entry.get("udid") == device["id"]:
            return "Appium is running."
        _kill(entry)
    # The execution agent doesn't name an Android device, so Appium would use any connected
    # one. Its default capabilities pin the chosen one.
    server: dict[str, Any] = {"address": "127.0.0.1", "port": 4723}
    if device and device["os"] == "Android":
        server["default-capabilities"] = {"appium:udid": device["id"]}
    config = _data_dir() / "appium.config.json"
    config.write_text(json.dumps({"server": server}), encoding="utf-8")
    proc = _spawn("appium", [appium_cmd() or "appium", "server", "--config", str(config)],
                  marker=config.name, env=_env(), udid=device["id"] if device else None)
    for _ in range(60):
        if appium_running():
            return "Appium was started."
        if proc.poll() is not None:
            break
        time.sleep(0.5)
    raise SetupError(f"Appium did not start: {_log_tail('appium')}")


def _start_tunnel(folder: Path | None) -> dict[str, Any]:
    proc = None
    if client_agent() is None:
        assert folder is not None
        extra = {}
        # A key in the client's own .env was put there for its tunnel server: keep it.
        try:
            own = (folder / ".env").read_text(encoding="utf-8", errors="replace")
        except OSError:
            own = ""
        has_own_key = re.search(r"^\s*(export\s+)?AUTOPILOT_API_KEY\s*=\s*[^\s#]", own, re.M)
        if not has_own_key and not os.environ.get("AUTOPILOT_API_KEY"):
            if not client.API_KEY:
                raise SetupError(client._MISSING_KEY_HELP)
            extra["AUTOPILOT_API_KEY"] = client.API_KEY
        script = str(folder / "tunnel_client.js")
        proc = _spawn("tunnel", [find("node") or "node", script], marker=script,
                      env=_env(**extra), cwd=str(folder))
    for _ in range(40):
        agent = client_agent()
        # Older clients don't report tunnelConnected.
        if agent and agent.get("tunnelConnected") is not False:
            return agent
        if proc and proc.poll() is not None:
            _remember("tunnel", None)
            break
        time.sleep(0.5)
    raise SetupError(
        "The tunnel client could not connect to the tunnel server. "
        + (_log_tail("tunnel") if _state().get("tunnel") or proc else "Check its own window.")
    )


# --------------------------------------------------------------- public api ----
def _tool_status() -> dict[str, Any]:
    agent, folder = client_agent(), tunnel_client_dir()
    return {
        "computer": {"Darwin": "macOS"}.get(_os_name(), _os_name()),
        "appium": {"installed": bool(appium_cmd()), "running": appium_running()},
        "tunnelClient": {
            "folder": str(folder) if folder else None,
            "running": agent is not None,
            "connected": bool(agent) and agent.get("tunnelConnected") is not False,
        },
    }


def _describe(names: list[str]) -> list[dict[str, str]]:
    return [{"name": n, "what": DOWNLOADS[n]} for n in names]


def _needs_confirmation(names: list[str]) -> dict[str, Any]:
    """Ask about every download before anything is changed."""
    return {
        "status": "needs_confirmation",
        "message": (
            "Nothing was downloaded or started. Ask the user whether these may be "
            "downloaded, then call this again with the ones they accept in `confirmedDownloads`."
        ),
        "done": [],
        "downloads": _describe(names),
    }


def _download_common(needed: list[str], tunnel_path: str | None, done: list[str]) -> Path | None:
    """Get the tunnel client and Appium if needed. Returns the tunnel client's folder."""
    folder = tunnel_client_dir(tunnel_path)
    if "tunnel-client" in needed:
        if folder is None:
            folder = _clone_tunnel_client()
            done.append(f"Downloaded the tunnel client to {folder}.")
        _npm(["ci", "--no-audit", "--no-fund"], "the tunnel client's packages", cwd=str(folder))
        done.append("Installed the tunnel client's packages.")
    if tunnel_path and folder:
        _remember("tunnel_dir", str(folder))
    if "appium" in needed:
        _npm(["install", "--prefix", str(_data_dir() / "appium"), "--no-audit", "--no-fund", "appium"],
             "Appium")
        done.append("Installed Appium for this plugin only.")
    return folder


def check_web(browser: str = "Chrome") -> dict[str, Any]:
    return {
        **_tool_status(),
        "notes": list(filter(None, [_node_problem()])),
        "downloadsNeeded": _describe(needed_downloads(None, browser=browser)),
    }


def start_web(
    browser: str = "Chrome", tunnel_path: str | None = None, confirmed: list[str] | None = None
) -> dict[str, Any]:
    done: list[str] = []
    try:
        if problem := _node_problem():
            raise SetupError(problem)
        needed = needed_downloads(None, tunnel_path, browser)
        unconfirmed = [n for n in needed if n not in (confirmed or [])]
        if unconfirmed:
            return _needs_confirmation(unconfirmed)
        folder = _download_common(needed, tunnel_path, done)
        # Checked again: it may only have looked missing because the packages were.
        if "browser" in needed and not _has_browser(folder, browser):
            name = PLAYWRIGHT_BROWSERS[browser]
            cli = str(Path("node_modules") / "playwright" / "cli.js")
            rc, out = run([find("node") or "node", cli, "install", name],
                          timeout=DOWNLOAD_TIMEOUT, cwd=str(folder))
            if rc != 0:
                raise SetupError(f"Installing the browser failed: {_tail(out)}")
            done.append(f"Installed Playwright's {name} browser.")
        done.append(_start_appium(None))
        agent = _start_tunnel(folder)
        done.append("The tunnel client is connected.")
        return {"status": "ready", "message": "Ready for a local web run.", "done": done,
                "platform": f"local,{agent['id']}"}
    except SetupError as e:
        return {"status": "failed", "message": str(e), "done": done}


def check(app: dict[str, Any] | None = None) -> dict[str, Any]:
    devices, notes = list_devices()
    if app:
        for d in devices:
            if d["state"] == "running" and d["os"] == app["os"]:
                d["appInstalled"] = app_installed(d, app)
    status = _tool_status()
    status["appium"]["drivers"] = sorted(appium_drivers())
    return {
        **status,
        "devices": devices,
        "notes": [*notes, *filter(None, [_node_problem()])],
        "downloadsNeeded": {
            name: _describe(needed_downloads(name))
            for name in sorted({d["os"] for d in devices})
        },
    }


def start(
    device_id: str,
    app: dict[str, Any] | None = None,
    app_path: str | None = None,
    tunnel_path: str | None = None,
    confirmed: list[str] | None = None,
) -> dict[str, Any]:
    done: list[str] = []

    def result(status: str, message: str, **extra: Any) -> dict[str, Any]:
        return {"status": status, "message": message, "done": done, **extra}

    try:
        devices, notes = list_devices()
        device = next((d for d in devices if d["id"] == device_id), None)
        if device is None:
            # An emulator's id changes from avd:<name> to its serial once it runs.
            device = next((d for d in devices if f"avd:{d['name']}" == device_id), None)
        if device is None:
            raise SetupError(f"No local device has the id {device_id}. {' '.join(notes)}")
        if app and app["os"] != device["os"]:
            raise SetupError(f"The app is for {app['os']}, but {device['name']} runs {device['os']}.")
        if _node_problem():
            raise SetupError(_node_problem())
        if device["os"] == "Android" and not _java_home():
            raise SetupError("A Java JDK is needed for Android. Install one, or Android Studio.")

        needed = needed_downloads(device["os"], tunnel_path)
        unconfirmed = [n for n in needed if n not in (confirmed or [])]
        if unconfirmed:
            return _needs_confirmation(unconfirmed)
        folder = _download_common(needed, tunnel_path, done)
        if "appium-driver" in needed and DRIVERS[device["os"]] not in appium_drivers():
            rc, out = run([appium_cmd() or "appium", "driver", "install", DRIVERS[device["os"]]],
                          timeout=DOWNLOAD_TIMEOUT)
            if rc != 0:
                raise SetupError(f"Installing the Appium driver failed: {_tail(out)}")
            done.append(f"Installed Appium's {DRIVERS[device['os']]} driver.")

        running = _boot(device)
        if running is None:
            return result("starting", f"{device['name']} is still starting. Call this again in a moment.")
        done.append(f"{running['name']} is running.")

        if app_path:
            _install_app(running, app_path)
            done.append(f"Installed {Path(app_path).name} on {running['name']}.")
        installed = app_installed(running, app) if app else None
        if app and installed is False:
            return result(
                "needs_app",
                f"The app under test ({app.get('packageName') or app.get('bundleId')}) is not on "
                f"{running['name']}. The platform doesn't store app files for local runs. Ask the "
                f"user for the {'.apk' if running['os'] == 'Android' else 'simulator .app'} file and "
                "pass it as `appPath`, or ask them to install it, then call this again.",
            )
        warnings = []
        if installed is None:
            warnings.append("Could not check whether the app is installed; ask the user to confirm it is.")
        if running["os"] == "iOS":
            warnings.append(
                "For iOS, the execution agent uses a connected iPhone first, otherwise the "
                "simulator named in its IOS_SIMULATOR_NAME setting (default 'iPhone 16'). "
                f"It may not be {running['name']}."
            )

        done.append(_start_appium(running))
        agent = _start_tunnel(folder)
        done.append("The tunnel client is connected.")
        return result("ready", "Ready for a local mobile run.",
                      platform=f"local,{agent['id']}", device=running, warnings=warnings)
    except SetupError as e:
        return result("failed", str(e))


def stop() -> list[str]:
    """Stop what start() began, and nothing else."""
    stopped, state = [], _state()
    for name, label in (("tunnel", "tunnel client"), ("appium", "Appium")):
        entry = state.get(name)
        if _is_ours(entry):
            _kill(entry)
            stopped.append(label)
        _remember(name, None)
    emulator = state.get("emulator")
    if _is_ours(emulator):
        serial = next((d["id"] for d in android_devices() if d["name"] == emulator["avd"]
                       and d["state"] == "running"), None)
        # Ask it to close first, so it can save its state.
        closing = serial is not None and _adb(serial, "emu", "kill")[0] == 0
        deadline = time.monotonic() + 30
        while closing and _is_ours(emulator) and time.monotonic() < deadline:
            time.sleep(0.5)
        if _is_ours(emulator):
            _kill(emulator)
        stopped.append(emulator["avd"])
    _remember("emulator", None)
    if state.get("simulator"):
        if run(["xcrun", "simctl", "shutdown", state["simulator"]["udid"]], timeout=40)[0] == 0:
            stopped.append(state["simulator"]["name"])
        _remember("simulator", None)
    return stopped
