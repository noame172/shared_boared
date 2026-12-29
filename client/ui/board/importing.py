"""Prepare the objects of an exported file for sending to the server.

One message to the server is limited in size, but a file may hold any number of objects,
so they are sent in several smaller groups ("batches"), one after another.
"""
from __future__ import annotations

import json

from common.models import EDITABLE_FIELDS, BoardObject, ValidationError
from common.protocol import MAX_TO_SERVER_BYTES

# Room for the objects in one message. The rest is left for the message's other fields.
MAX_BATCH_BYTES = MAX_TO_SERVER_BYTES - 1024


def split_into_batches(items, username: str) -> list[list[dict]]:
    """Check every object, then group them. Raises ValidationError if any object is bad.

    Checking everything BEFORE sending anything means a bad file changes nothing.
    """
    if not isinstance(items, list):
        raise ValidationError("objects must be a list")

    batches: list[list[dict]] = [[]]
    batch_bytes = 0
    for item in items:
        item = _checked(item, username)
        item_bytes = len(json.dumps(item, separators=(",", ":"))) + 1  # +1 for the comma between objects
        if batch_bytes + item_bytes > MAX_BATCH_BYTES:
            batches.append([])
            batch_bytes = 0
        batches[-1].append(item)
        batch_bytes += item_bytes
    return batches


def _checked(item, username: str) -> dict:
    """Keep only what the server uses, after checking it with the same rules the server has."""
    if not isinstance(item, dict):
        raise ValidationError("object must be a JSON object")
    fields = {name: item[name] for name in EDITABLE_FIELDS if name in item}
    BoardObject.create(item.get("kind"), fields, username)  # raises ValidationError if something is wrong
    return {"kind": item.get("kind"), **fields}
