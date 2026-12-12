from __future__ import annotations

import asyncio
import ssl
from pathlib import Path

import trustme
from aiohttp import web

import rstream


async def test_websocket_eof_during_reconnect_preserves_last_inventory(
    tmp_path: Path,
) -> None:
    ca = trustme.CA()
    ca_file = tmp_path / "ca.pem"
    ca.cert_pem.write_to_path(ca_file)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ca.issue_cert("localhost").configure_cert(tls)
    attempts = 0

    async def watch(request: web.Request) -> web.StreamResponse:
        nonlocal attempts
        attempts += 1
        if attempts == 2:
            # Drop the connection before sending the upgrade response.
            assert request.transport is not None
            request.transport.close()
            return web.Response()
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        rows = [{"id": "before" if attempts == 1 else "after"}]
        await ws.send_json({"type": "state.initial", "object": {"clients": rows}})
        await ws.close()
        return ws

    app = web.Application()
    app.router.add_get("/api/websocket", watch)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=tls)
        await site.start()
        async with (
            rstream.Client(
                engine=f"localhost:{runner.addresses[0][1]}",
                tls=rstream.TLSOptions(ca_file=str(ca_file)),
                read_config_file=False,
            ) as client,
            client.watch_inventory(
                clients=rstream.ClientFilters(), transport="websocket"
            ) as stream,
        ):
            first = await asyncio.wait_for(anext(stream), 5)
            assert not first.stale and first.clients == ({"id": "before"},)
            stale = await asyncio.wait_for(anext(stream), 5)
            assert stale.stale and stale.clients == first.clients
            fresh = await asyncio.wait_for(anext(stream), 5)
            assert not fresh.stale and fresh.clients == ({"id": "after"},)
            assert attempts == 3
    finally:
        await runner.cleanup()
