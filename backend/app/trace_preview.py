"""Bounded projection of the controlled Playwright archive already stored with a run."""

import json
import math
import re
from io import BytesIO
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError

from app.core.errors import ValidationFailed

MEMBER = re.compile(r"(?:\d+-)?trace\.trace")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
MAX_UNCOMPRESSED = 4_000_000
MAX_EVENTS = 250


def timestamp(value):
    if type(value) in (int, float) and 0 <= value < 1e13 and math.isfinite(value):
        return value
    return None


def preview(data: bytes) -> dict:
    calls = []
    try:
        with ZipFile(BytesIO(data)) as archive:
            members = [entry for entry in archive.infolist() if MEMBER.fullmatch(entry.filename)]
            if not members or len(members) > 16 or sum(e.file_size for e in members) > MAX_UNCOMPRESSED:
                raise ValidationFailed("Trace archive exceeds the preview limits")
            for entry in members:
                pending = {}
                for line in archive.read(entry).splitlines():
                    event = json.loads(line)
                    if not isinstance(event, dict) or not isinstance(event.get("callId"), str):
                        continue
                    if event.get("type") == "before":
                        start = timestamp(event.get("startTime"))
                        cls, method = event.get("class"), event.get("method")
                        if start is None or not all(isinstance(x, str) and NAME.fullmatch(x) for x in (cls, method)):
                            continue
                        action = {"operation": f"{cls}.{method}", "start": start, "duration_ms": None}
                        pending[event["callId"]] = action
                        calls.append(action)
                    elif event.get("type") == "after":
                        action = pending.pop(event["callId"], None)
                        end = timestamp(event.get("endTime"))
                        if action is not None and end is not None and end >= action["start"]:
                            action["duration_ms"] = round(end - action["start"], 1)
    except (BadZipFile, ValueError, RuntimeError, CompressionError) as exc:
        raise ValidationFailed("Trace archive cannot be previewed") from exc
    calls.sort(key=lambda call: call["start"])
    start = calls[0]["start"] if calls else 0
    return {
        "total": len(calls),
        "events": [
            {"operation": row["operation"], "offset_ms": round(row["start"] - start, 1),
             "duration_ms": row["duration_ms"]}
            for row in calls[:MAX_EVENTS]
        ],
    }
