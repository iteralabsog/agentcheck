import json
from collections.abc import AsyncIterator


def parse_sse(raw: str) -> list[dict]:
    events = []
    for block in raw.split("\n\n"):
        if not block.strip() or block.lstrip().startswith(":"):
            continue
        event_id = None
        event_type = None
        data = None
        for line in block.splitlines():
            if line.startswith("id:"):
                event_id = line[3:].strip()
            elif line.startswith("event:"):
                event_type = line[6:].strip()
            elif line.startswith("data:"):
                data = line[5:].strip()
        if data is None:
            continue
        events.append({"id": event_id, "type": event_type, "data": json.loads(data)})
    return events


async def read_sse(chunks: AsyncIterator[str]) -> list[dict]:
    body = ""
    async for chunk in chunks:
        body += chunk
    return parse_sse(body)
