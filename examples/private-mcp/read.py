"""Read the recorder's free space from the agent host."""

from __future__ import annotations

import asyncio

from mcp import Client
from mcp.types import TextContent


async def main() -> None:
    async with Client("http://127.0.0.1:18221/mcp") as client:
        result = await client.call_tool("recording_space", {})
        if result.is_error or not result.content:
            raise RuntimeError("The recorder could not report its free space")
        reading = result.content[0]
        if not isinstance(reading, TextContent):
            raise RuntimeError("Expected the number of free bytes")
        print(f"Free bytes: {int(reading.text)}")


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(main(), timeout=15))
