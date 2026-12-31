"""Checks that what the plugin tells Claude matches what the server offers."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import tools  # noqa: E402

_TOOL_LIKE = re.compile(
    r"\b(?:add|analyze|clone|compare|create|fetch|get|run|save|schedule|stop|update|upload|wait)"
    r"_[a-z_]+\b"
)
# Playwright locator methods, a bundled script, and a sample element name.
_NOT_TOOLS = re.compile(r"get_by_\w+|fetch_swagger|create_client_button")


async def test_skills_agents_and_readme_only_name_real_tools():
    real = {t.name for t in await tools.mcp.list_tools()}
    files = [*ROOT.glob("skills/*/SKILL.md"), *ROOT.glob("agents/*.md"), ROOT / "README.md"]
    unknown = {
        f"{path.relative_to(ROOT)}: {name}"
        for path in files
        for name in _TOOL_LIKE.findall(path.read_text(encoding="utf-8"))
        if name not in real and not _NOT_TOOLS.fullmatch(name)
    }
    assert not unknown, sorted(unknown)


async def test_server_instructions_fit_and_only_name_real_tools():
    text = tools.mcp.instructions
    assert text and len(text) <= 2048  # Claude Code cuts longer instructions
    real = {t.name for t in await tools.mcp.list_tools()}
    assert set(_TOOL_LIKE.findall(text)) <= real
