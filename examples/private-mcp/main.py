"""Serve a recorder's free space over a private Streamable HTTP connection."""

from __future__ import annotations

import argparse
import asyncio
import shutil
from contextlib import suppress
from pathlib import Path

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.applications import Starlette

import rstream

ADAPTER = "127.0.0.1:18221"


def application(directory: Path) -> Starlette:
    if not directory.is_dir():
        raise ValueError("Select an existing recording directory")

    server = MCPServer("recorder")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def recording_space() -> int:
        """Return free bytes on the filesystem that stores the recordings."""
        usage = await asyncio.to_thread(shutil.disk_usage, directory)
        return usage.free

    # The HTTP client addresses the adapter on its own machine.
    return server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            allowed_hosts=[ADAPTER],
            allowed_origins=[f"http://{ADAPTER}"],
        ),
    )


async def main(directory: Path) -> None:
    app = application(directory)
    async with (
        app.router.lifespan_context(app),
        rstream.Client.from_env() as client,
        await client.connect() as control,
    ):
        tunnel = await control.create_tunnel(publish=False)
        print(f"rstream nc -L {ADAPTER} -R rstrm://{tunnel.id}", flush=True)
        await rstream.asgi.serve(app, tunnel)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    with suppress(KeyboardInterrupt):
        asyncio.run(main(parser.parse_args().directory))
