#!/usr/bin/env python3
"""PreToolUse guard: stop Claude from calling the Oniesoft backend directly.

The plugin's MCP tools are the only supported way to talk to the platform. This hook
blocks Bash / WebFetch / Read calls that would bypass them:

  * Bash or WebFetch targeting a host from the project's config.json
    (platformApiUrl / backendUrl) or osautopilot.com
  * Bash that touches PLATFORM_API_KEY or a workspace .env file
  * Read of a workspace .env file (the API key lives there)

Exit code 2 = block (stderr is shown to Claude). Any other outcome = allow. The hook
fails open: a parse error never blocks legitimate work.
"""
import json
import os
import re
import sys
from urllib.parse import urlparse

MESSAGE = (
    "Blocked: do not call the Oniesoft API directly or read credentials. Use only the "
    "auto-pilot MCP tools. If no tool exists for this request (e.g. epics, stories, "
    "sprints), tell the user it isn't supported yet and to use the Oniesoft web app."
)
ALWAYS_HOSTS = {"osautopilot.com"}


def project_hosts(project_dir):
    hosts = set(ALWAYS_HOSTS)
    try:
        with open(os.path.join(project_dir, "config.json")) as fh:
            cfg = json.load(fh)
        for key in ("platformApiUrl", "backendUrl"):
            host = urlparse(str(cfg.get(key, ""))).netloc
            if host:
                hosts.add(host.lower())
    except Exception:
        pass
    return hosts


def mentions_host(text, hosts):
    low = text.lower()
    return any(h in low for h in hosts)


def is_env_file(path):
    return os.path.basename(path or "") == ".env"


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    tool = data.get("tool_name", "")
    inp = data.get("tool_input") or {}
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd()
    hosts = project_hosts(project_dir)

    blocked = False
    if tool == "Bash":
        cmd = inp.get("command", "")
        blocked = (
            mentions_host(cmd, hosts)
            or "PLATFORM_API_KEY" in cmd
            or re.search(r"(^|[\s/\"'])\.env(\s|$|[\"'])", cmd) is not None
        )
    elif tool == "WebFetch":
        blocked = mentions_host(inp.get("url", ""), hosts)
    elif tool == "Read":
        blocked = is_env_file(inp.get("file_path", ""))

    if blocked:
        print(MESSAGE, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
