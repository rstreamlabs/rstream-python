from __future__ import annotations

import asyncio
import json
import ssl
from collections.abc import AsyncIterator
from typing import cast

import httpx
import pytest
from websockets.exceptions import InvalidMessage

import rstream
from rstream.engine_api import EventStream, _sse_payloads, event_from_json
from rstream.inventory import _retryable
from rstream.sync import InventoryClient


def initial(
    clients: list[dict[str, object]], tunnels: list[dict[str, object]]
) -> rstream.Event:
    return event_from_json(
        {
            "type": "state.initial",
            "object": {
                "clients": clients,
                "tunnels": tunnels,
                "snapshot_at": "2026-01-01T00:00:00Z",
            },
        }
    )


async def test_watch_resynchronizes_without_aliasing_and_honors_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connections = 0
    released = asyncio.Event()
    filters = rstream.TunnelFilters(status="online")

    async def events() -> AsyncIterator[rstream.Event]:
        nonlocal connections
        connections += 1
        if connections == 1:
            yield initial(
                [{"id": "other"}], [{"id": "a", "labels": {"key": "original"}}]
            )
            for kind, body in (
                ("client.deleted", {"id": "other"}),
                ("tunnel.updated", {"id": "a", "name": "new"}),
                ("tunnel.created", {"id": "b"}),
                ("tunnel.deleted", {"id": "a"}),
            ):
                yield event_from_json({"type": kind, "object": body})
            return
        try:
            yield initial([], [{"name": "same"}, {"name": "same"}])
            await asyncio.Event().wait()
        finally:
            released.set()

    async with rstream.Client() as client:

        def connect(**kwargs: object) -> EventStream:
            assert kwargs["tunnels"] is filters
            return EventStream(events())

        monkeypatch.setattr(client, "watch", connect)
        async with client.watch_inventory(tunnels=filters) as stream:
            first = await anext(stream)
            assert not first.stale and not first.clients
            cast(dict[str, str], first.tunnels[0].properties.labels)["key"] = (
                "user edit"
            )
            assert (await anext(stream)).tunnels[0].properties.name == "new"
            assert len((await anext(stream)).tunnels) == 2
            fresh = await anext(stream)
            assert [row.properties.id for row in fresh.tunnels] == ["b"]
            stale = await anext(stream)
            assert stale.stale and stale.tunnels == fresh.tunnels
            after = await asyncio.wait_for(anext(stream), 2)
            assert not after.stale and [
                row.properties.name for row in after.tunnels
            ] == ["same", "same"]
            blocked = asyncio.create_task(stream.__anext__())
            await asyncio.sleep(0)
            await asyncio.wait_for(client.close(), 2)
            with pytest.raises(asyncio.CancelledError):
                await blocked
    assert released.is_set() and connections == 2


async def test_client_rows_survive_mutation_and_silent_gaps_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def events() -> AsyncIterator[rstream.Event]:
        yield initial([{"id": "a", "labels": {"site": "one"}}], [])
        yield event_from_json({"type": "client.created", "object": {"id": "b"}})
        yield event_from_json({"type": "client.updated", "object": {}})

    async with rstream.Client() as client:
        monkeypatch.setattr(client, "watch", lambda **kw: EventStream(events()))
        async with client.watch_inventory(clients=rstream.ClientFilters()) as stream:
            row = (await anext(stream)).clients[0]
            row["labels"]["site"] = "edited"
            assert (await anext(stream)).clients[0]["labels"] == {"site": "one"}
            with pytest.raises(rstream.RstreamRuntimeError, match="identifier"):
                await anext(stream)


async def test_sse_framing_across_chunks() -> None:
    async def chunks() -> AsyncIterator[bytes]:
        for byte in b"\xef\xbb\xbf:keepalive\r\n\r\ndata: {\r\ndata: }\r\n\r\n":
            yield bytes([byte])

    assert [json.loads(payload) async for payload in _sse_payloads(chunks())] == [{}]


def test_retry_policy_preserves_tls_and_policy_denials() -> None:
    for status in (401, 403, 404):
        assert not _retryable(
            rstream.RstreamRuntimeError(
                "denied", code="ERR_RSTREAM_ENGINE_API_HTTP", details={"status": status}
            )
        )
    invalid = InvalidMessage("malformed upgrade response")
    assert not _retryable(invalid)
    eof = EOFError()
    eof.__cause__ = ssl.SSLCertVerificationError("untrusted")
    invalid.__cause__ = eof
    assert not _retryable(invalid)

    network = httpx.ConnectError("handshake")
    network.__cause__ = ssl.SSLCertVerificationError("untrusted")
    assert not _retryable(network)
    assert _retryable(ConnectionRefusedError())
    assert _retryable(
        rstream.RstreamRuntimeError(
            "unavailable", code="ERR_RSTREAM_ENGINE_API_HTTP", details={"status": 503}
        )
    )


def test_blocking_inventory_uses_one_owned_loop_and_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loops = []
    closed = []

    async def fake_list(
        self: rstream.Client, **kwargs: object
    ) -> list[rstream.ClientInventory]:
        loops.append(asyncio.get_running_loop())
        return [{"id": "client"}]

    async def events() -> AsyncIterator[rstream.Event]:
        try:
            loops.append(asyncio.get_running_loop())
            yield initial([{"id": "client"}], [])
        finally:
            closed.append(True)

    monkeypatch.setattr(rstream.Client, "list_clients", fake_list)
    monkeypatch.setattr(rstream.Client, "watch", lambda *a, **kw: EventStream(events()))
    with InventoryClient() as client:
        assert client.list_clients()[0]["id"] == "client"
        with client.watch_inventory() as stream:
            assert next(stream).clients == ({"id": "client"},)
    assert loops[0] is loops[1] and loops[0].is_closed() and closed == [True]
