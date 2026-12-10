"""Pure helpers for updating test cases and utils.

No I/O here — everything is deterministic so it can be unit-tested directly.

The backend's single-entity reads (``GET /testcases/v1/get/{id}``) don't return the
element/util ID lists linked to a test case, so the "before" state is recovered by
parsing the stored steps, and the added/removed lists the update endpoints expect
are diffs between the old and new steps.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable

_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
ELEMENT_REF_RE = re.compile(rf"el:({_UUID})")
UTIL_REF_RE = re.compile(rf'execute\s+util\s+"({_UUID})"', re.IGNORECASE)
# Test-data placeholder, e.g. enter "<no_match_title>" in "el:..."
PLACEHOLDER_RE = re.compile(r"<([A-Za-z_][A-Za-z0-9_]*)>")


def unique(ids: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in ids:
        i = raw.lower()
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def normalize_steps(steps: str | list[str] | None) -> str:
    """One canonical string: ``\\n`` separators, no trailing blank lines.

    The backend has been seen storing ``\\r\\n``; normalising both sides lets an
    unchanged step list compare equal.
    """
    if steps is None:
        return ""
    if isinstance(steps, list):
        steps = "\n".join(steps)
    lines = steps.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join(line.rstrip() for line in lines).strip("\n")


def extract_element_ids(steps: str | None) -> list[str]:
    """Unique ``el:<uuid>`` references, lower-cased, in order of first appearance."""
    return unique(ELEMENT_REF_RE.findall(steps or ""))


def extract_util_ids(steps: str | None) -> list[str]:
    """Unique ``execute util "<uuid>"`` references, in order of first appearance."""
    return unique(UTIL_REF_RE.findall(steps or ""))


def extract_placeholders(steps: str | None) -> list[str]:
    return list(dict.fromkeys(PLACEHOLDER_RE.findall(steps or "")))


def diff_ids(old: Iterable[str], new: Iterable[str]) -> tuple[list[str], list[str]]:
    """Return ``(added, removed)`` — order follows ``new`` / ``old`` respectively."""
    old_l = unique(old)
    new_l = unique(new)
    old_s, new_s = set(old_l), set(new_l)
    return [i for i in new_l if i not in old_s], [i for i in old_l if i not in new_s]


# ----------------------------------------------------------------- test data ----

TestDataRows = list[dict[str, dict[str, Any]]]


def parse_test_data(raw: Any) -> TestDataRows:
    """Parse stored test data into a list of rows (``{field: {value, type}}``).

    The backend returns test data as a JSON *string* shaped like
    ``[{"data": {"<field>": {"value": "...", "type": "text"}}}]``. Each list entry
    is one data row. Empty/None yields ``[]``. Raises ``ValueError`` on anything
    unrecognisable so a caller never overwrites data it couldn't read.
    """
    if raw in (None, "", "null", "[]"):
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as e:
            raise ValueError(f"Stored test data is not valid JSON: {e}") from e
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        raise ValueError(f"Unexpected stored test data type: {type(raw).__name__}")

    rows: TestDataRows = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValueError("Unexpected test data row (not an object)")
        data = entry.get("data", entry)
        if not isinstance(data, dict):
            raise ValueError("Unexpected test data row (data is not an object)")
        row: dict[str, dict[str, Any]] = {}
        for field, val in data.items():
            if isinstance(val, dict):
                row[field] = {
                    "value": "" if val.get("value") is None else str(val.get("value")),
                    "type": val.get("type") or "text",
                }
            else:  # bare value
                row[field] = {"value": "" if val is None else str(val), "type": "text"}
        rows.append(row)
    return rows


def util_override_keys(row: dict[str, Any], util_ids: Iterable[str]) -> list[str]:
    """Keys in ``row`` that override test data of any util in ``util_ids``
    (``<field>_i<N>_<util-uuid>``)."""
    targets = {u.lower() for u in util_ids}
    out = []
    for key in row:
        m = re.search(rf"_i\d+_({_UUID})$", key)
        if m and m.group(1).lower() in targets:
            out.append(key)
    return out


def merge_test_data(
    rows: TestDataRows,
    set_fields: dict[str, dict[str, Any]] | None = None,
    remove_fields: Iterable[str] | None = None,
    removed_util_ids: Iterable[str] | None = None,
) -> tuple[TestDataRows, list[str]]:
    """Apply changes to every row; return ``(new_rows, dropped_override_keys)``.

    The backend replaces test data wholesale, so the result is the complete set
    to send — unchanged fields included.
    """
    new_rows = [dict(r) for r in rows] or ([{}] if set_fields else [])
    remove = set(remove_fields or [])
    dropped: list[str] = []
    for row in new_rows:
        for key in util_override_keys(row, removed_util_ids or []):
            row.pop(key, None)
            if key not in dropped:
                dropped.append(key)
        for key in remove:
            row.pop(key, None)
        for key, val in (set_fields or {}).items():
            row[key] = {"value": val["value"], "type": val.get("type") or "text"}
    return new_rows, dropped


def to_test_data_payload(rows: TestDataRows) -> dict[str, Any]:
    """Wire format: ``testData`` plus the ``headers``/``rows`` grid the web UI sends."""
    headers: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        for key, val in row.items():
            if key not in seen:
                seen.add(key)
                headers.append({"name": key, "type": val.get("type") or "text"})
    grid = [[row.get(h["name"], {}).get("value", "") for h in headers] for row in rows]
    return {
        "testData": [{"data": row} for row in rows],
        "headers": headers,
        "rows": grid,
    }
