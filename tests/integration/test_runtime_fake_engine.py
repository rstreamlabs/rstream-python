from __future__ import annotations

import asyncio
import ssl
from contextlib import suppress
from pathlib import Path

import pytest
import trustme
from google.protobuf.wrappers_pb2 import StringValue

import rstream
import rstream.asgi as rstream_asgi
from rstream._proto import rstream_pb2 as pb
from rstream.protocol import read_message, write_message


async def start_uppercase_server() -> tuple[asyncio.AbstractServer, str, int]:
    async def echo(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            while data := await reader.read(64 * 1024):
                writer.write(data.upper())
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(echo, "127.0.0.1", 0)
    sockets = server.sockets
    assert sockets
    address = sockets[0].getsockname()
    assert isinstance(address, tuple)
    return server, str(address[0]), int(address[1])


@pytest.mark.asyncio
async def test_guest_lifecycle(tmp_path: Path) -> None:
    auth = rstream.TunnelAuth(guest=rstream.GuestAccess(emails=("alex@example.org",)))
    async with (
        await FakeEngine.start(tmp_path) as engine,
        client_for(engine) as client,
        await client.connect() as control,
    ):
        with pytest.raises(rstream.UnsupportedFeatureError):
            await control.create_tunnel(protocol="http", auth=auth)
        assert engine.open_tunnel_requests == 0
    async with await FakeEngine.start(tmp_path) as engine:
        engine.guest_methods = ("email", "github_org")
        async with client_for(engine) as client, await client.connect() as control:
            with pytest.raises(rstream.RstreamRuntimeError):
                await control.create_tunnel(
                    protocol="http", auth=auth, rstream_auth=True
                )
            with pytest.raises(rstream.RstreamRuntimeError):
                await control.create_tunnel(protocol="http", auth=auth, publish=False)
            assert engine.open_tunnel_requests == 0
            tunnel = await control.create_tunnel(
                protocol="http", auth=auth, token_auth=True
            )
            assert tunnel.properties.guest_auth == "email"
            assert "alex@" not in repr(tunnel.properties)
            await tunnel.close()
            with pytest.raises(rstream.ProtocolError):
                await control.create_tunnel(
                    protocol="http",
                    auth=rstream.TunnelAuth(
                        guest=rstream.GuestAccess(github_org="atelier")
                    ),
                )
        assert engine.close_tunnel_requests == 2


@pytest.mark.asyncio
async def test_connect_create_and_close_tunnel(tmp_path: Path) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        client = client_for(engine)

        async with await client.connect() as control:
            tunnel = await control.create_tunnel(
                protocol="http",
                http_version="http/1.1",
                publish=True,
            )
            assert tunnel.id == "tun_test_1"
            assert tunnel.forwarding_address == "https://test.localhost"
            await tunnel.close()

        assert engine.open_tunnel_requests == 1
        assert engine.close_tunnel_requests == 1


@pytest.mark.asyncio
async def test_negotiated_liveness_tolerates_delayed_acknowledgement(
    tmp_path: Path,
) -> None:
    async with await FakeEngine.start(
        tmp_path,
        liveness=(1_000, 1_000),
        acknowledge_heartbeats=True,
        heartbeat_acknowledgement_delay=0.8,
    ) as engine:
        control = await client_for(engine, heartbeat_interval=1.0).connect()

        await asyncio.wait_for(engine.first_heartbeat.wait(), timeout=0.5)
        assert engine.open_control_request is not None
        assert engine.open_control_request.liveness.heartbeat_interval_ms == 1_000
        assert engine.heartbeats[0].sequence == 1
        await asyncio.sleep(1.1)
        assert not control.closed

        await control.close()


@pytest.mark.asyncio
async def test_negotiated_liveness_tolerates_a_dropped_heartbeat(
    tmp_path: Path,
) -> None:
    async with await FakeEngine.start(
        tmp_path,
        liveness=(1_000, 2_500),
        acknowledge_heartbeats=True,
        heartbeat_acknowledgement_every=2,
    ) as engine:
        control = await client_for(engine, heartbeat_interval=1.0).connect()

        for sequence in range(1, 5):
            heartbeat = await asyncio.wait_for(
                engine.observed_heartbeats.get(), timeout=2.0
            )
            assert heartbeat.sequence == sequence
            assert not control.closed

        await control.close()


@pytest.mark.asyncio
async def test_liveness_is_not_starved_by_a_stalled_proxy_tls_handshake(
    tmp_path: Path,
) -> None:
    accepted = asyncio.Event()
    release = asyncio.Event()
    blackhole_writers: set[asyncio.StreamWriter] = set()

    async def blackhole(
        _reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        blackhole_writers.add(writer)
        accepted.set()
        await release.wait()
        writer.close()
        await writer.wait_closed()

    blackhole_server = await asyncio.start_server(blackhole, "127.0.0.1", 0)
    socket = blackhole_server.sockets[0]
    host, port = socket.getsockname()[:2]
    try:
        async with await FakeEngine.start(
            tmp_path,
            liveness=(1_000, 1_500),
            acknowledge_heartbeats=True,
        ) as engine:
            control = await client_for(engine, heartbeat_interval=1.0).connect()
            tunnel = await control.create_tunnel()
            proxy_response = asyncio.create_task(
                engine.request_proxy_connection(
                    tunnel.id,
                    "blocked-stream",
                    proxy_endpoint=f"{host}:{port}",
                )
            )

            await asyncio.wait_for(accepted.wait(), timeout=0.5)
            await asyncio.sleep(1.9)
            assert not control.closed

            await control.close()
            proxy_response.cancel()
            await asyncio.gather(proxy_response, return_exceptions=True)
    finally:
        release.set()
        for writer in blackhole_writers:
            writer.close()
        await asyncio.gather(
            *(writer.wait_closed() for writer in blackhole_writers),
            return_exceptions=True,
        )
        blackhole_server.close()
        await blackhole_server.wait_closed()


@pytest.mark.asyncio
async def test_negotiated_liveness_expires_when_acknowledgements_stop(
    tmp_path: Path,
) -> None:
    async with await FakeEngine.start(
        tmp_path,
        liveness=(1_000, 1_000),
    ) as engine:
        control = await client_for(engine, heartbeat_interval=1.0).connect()

        with pytest.raises(rstream.RstreamRuntimeError) as exc:
            await asyncio.wait_for(control.done(), timeout=1.5)

        assert exc.value.code == "ERR_RSTREAM_CONTROL_LIVENESS"


@pytest.mark.asyncio
async def test_negotiated_liveness_rejects_future_acknowledgement(
    tmp_path: Path,
) -> None:
    async with await FakeEngine.start(
        tmp_path,
        liveness=(1_000, 60_000),
        acknowledge_heartbeats=True,
        heartbeat_acknowledgement_offset=1,
    ) as engine:
        control = await client_for(engine, heartbeat_interval=1.0).connect()

        with pytest.raises(rstream.ProtocolError):
            await asyncio.wait_for(control.done(), timeout=0.5)


@pytest.mark.asyncio
async def test_negotiated_liveness_rejects_replayed_acknowledgement(
    tmp_path: Path,
) -> None:
    async with await FakeEngine.start(
        tmp_path,
        liveness=(1_000, 60_000),
        acknowledge_heartbeats=True,
        duplicate_heartbeat_acknowledgement=True,
    ) as engine:
        control = await client_for(engine, heartbeat_interval=1.0).connect()

        with pytest.raises(rstream.ProtocolError):
            await asyncio.wait_for(control.done(), timeout=0.5)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "liveness",
    [(2_000, 60_000), (1_000, 999), (1_000, 900_001)],
)
async def test_connect_rejects_invalid_server_liveness_policy(
    tmp_path: Path,
    liveness: tuple[int, int],
) -> None:
    async with await FakeEngine.start(tmp_path, liveness=liveness) as engine:
        with pytest.raises(rstream.ProtocolError):
            await client_for(engine, heartbeat_interval=1.0).connect()


@pytest.mark.asyncio
async def test_published_tcp_options_and_local_validation(tmp_path: Path) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        client = client_for(engine)

        async with await client.connect() as control:
            tunnel = await control.create_tunnel(
                protocol="tcp",
                port=10042,
                allow_cross_region_routing=True,
            )
            assert tunnel.forwarding_address == "test.localhost:10042 (tcp)"
            assert tunnel.properties.allow_cross_region_routing is True
            with pytest.raises(
                rstream.RstreamRuntimeError, match="do not accept"
            ) as exc:
                await control.create_tunnel(
                    protocol="tcp",
                    hostname="ssh.example.test",
                )
            assert exc.value.code == "ERR_RSTREAM_INVALID_TUNNEL"
            http_tunnel = await control.create_tunnel(
                protocol="http",
                allow_cross_region_routing=True,
            )
            assert http_tunnel.properties.allow_cross_region_routing is True

        assert engine.open_tunnel_requests == 2


@pytest.mark.asyncio
async def test_dial_private_tunnel_with_and_without_zero_rtt(tmp_path: Path) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        client = client_for(engine)

        async with await client.dial("private-api", zero_rtt=False) as stream:
            stream.write(b"ping")
            await stream.drain()
            assert await stream.readexactly(4) == b"PONG"

        async with await client.dial("private-api", zero_rtt=True) as stream:
            stream.write(b"ping")
            await stream.drain()
            assert await stream.readexactly(4) == b"PONG"

        assert engine.stream_requests == [
            ("private-api", False),
            ("private-api", True),
        ]


@pytest.mark.asyncio
async def test_control_open_timeout_is_bounded(tmp_path: Path) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        engine.next_control_hang = True
        client = client_for(engine, operation_timeout=0.05)

        with pytest.raises(rstream.RstreamRuntimeError) as exc:
            await client.connect()

        assert exc.value.code == "ERR_RSTREAM_OPERATION_TIMEOUT"


@pytest.mark.asyncio
async def test_open_tunnel_timeout_is_bounded_and_retryable(
    tmp_path: Path,
) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        client = client_for(engine, operation_timeout=0.05)

        async with await client.connect() as control:
            engine.next_open_tunnel_hang = True

            with pytest.raises(rstream.RstreamRuntimeError) as exc:
                await control.create_tunnel()

            assert exc.value.code == "ERR_RSTREAM_OPERATION_TIMEOUT"

            tunnel = await control.create_tunnel()
            assert tunnel.id == "tun_test_1"

        assert engine.open_tunnel_requests == 2


@pytest.mark.asyncio
async def test_close_tunnel_timeout_is_bounded_and_retryable(
    tmp_path: Path,
) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        client = client_for(engine, operation_timeout=0.05)

        async with await client.connect() as control:
            tunnel = await control.create_tunnel()
            engine.next_close_tunnel_hang = True

            with pytest.raises(rstream.RstreamRuntimeError) as exc:
                await tunnel.close()

            assert exc.value.code == "ERR_RSTREAM_OPERATION_TIMEOUT"
            assert bool(tunnel.closed) is False

            await tunnel.close()
            assert bool(tunnel.closed) is True
            assert engine.close_tunnel_requests == 2


@pytest.mark.asyncio
async def test_concurrent_close_tunnel_sends_one_request(tmp_path: Path) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        client = client_for(engine)

        async with await client.connect() as control:
            tunnel = await control.create_tunnel()

            await asyncio.gather(tunnel.close(), tunnel.close(), tunnel.close())

        assert engine.close_tunnel_requests == 1


@pytest.mark.asyncio
async def test_close_control_channel_timeout_is_bounded(tmp_path: Path) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        client = client_for(engine, operation_timeout=0.05)
        control = await client.connect()
        engine.next_close_control_hang = True

        with pytest.raises(rstream.RstreamRuntimeError) as exc:
            await control.close()

        assert exc.value.code == "ERR_RSTREAM_OPERATION_TIMEOUT"
        assert control.closed


@pytest.mark.asyncio
async def test_stream_handshake_timeout_is_bounded(tmp_path: Path) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        engine.next_stream_hang = True
        client = client_for(engine, operation_timeout=0.05)

        with pytest.raises(rstream.RstreamRuntimeError) as exc:
            await client.dial("private-api", zero_rtt=False)

        assert exc.value.code == "ERR_RSTREAM_OPERATION_TIMEOUT"


@pytest.mark.asyncio
async def test_empty_stream_response_is_protocol_error(tmp_path: Path) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        engine.next_stream_empty_response = True
        client = client_for(engine)

        with pytest.raises(rstream.ProtocolError, match="empty StreamRsp"):
            await client.dial("private-api", zero_rtt=False)


@pytest.mark.asyncio
async def test_proxy_connection_delivery_round_trip(tmp_path: Path) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        client = client_for(engine, zero_rtt=False)

        async with await client.connect() as control:
            tunnel = await control.create_tunnel()
            response_waiter = asyncio.create_task(
                engine.request_proxy_connection(tunnel.id, "stream_proxy_1")
            )
            app_stream = await asyncio.wait_for(tunnel.accept(), timeout=1)
            engine_stream = await engine.next_proxy_stream()
            response = await response_waiter

            assert response.WhichOneof("payload") == "proxy_conn_rsp"
            assert response.proxy_conn_rsp.stream_id == "stream_proxy_1"
            assert not response.proxy_conn_rsp.HasField("error")

            app_stream.write(b"ping")
            await app_stream.drain()
            assert await engine_stream.readexactly(4) == b"ping"

            engine_stream.write(b"PONG")
            await engine_stream.drain()
            assert await app_stream.readexactly(4) == b"PONG"

            app_stream.close()
            engine_stream.close()
            await asyncio.gather(
                app_stream.wait_closed(),
                engine_stream.wait_closed(),
                return_exceptions=True,
            )


@pytest.mark.asyncio
async def test_asgi_detects_peer_close_during_response(tmp_path: Path) -> None:
    closed = asyncio.Event()

    async def app(
        scope: rstream_asgi.ASGIScope,
        receive: rstream_asgi.Receive,
        send: rstream_asgi.Send,
    ) -> None:
        await receive()
        await send({"type": "http.response.start", "status": 200})
        if await receive() == {"type": "http.disconnect"}:
            closed.set()

    async with (
        await FakeEngine.start(tmp_path) as engine,
        client_for(engine) as client,
        await client.connect() as control,
    ):
        tunnel = await control.create_tunnel()
        serving = asyncio.create_task(rstream_asgi.serve(app, tunnel))
        try:
            reply = await engine.request_proxy_connection(tunnel.id, "asgi-disconnect")
            assert not reply.proxy_conn_rsp.HasField("error")
            async with await engine.next_proxy_stream() as peer:
                peer.write(b"GET / HTTP/1.1\r\nHost: test\r\n\r\n")
                await peer.drain()
                status = await asyncio.wait_for(peer.readexactly(12), timeout=2)
                assert status == b"HTTP/1.1 200"
                assert not closed.is_set()
            await asyncio.wait_for(closed.wait(), timeout=2)
        finally:
            serving.cancel()
            await asyncio.gather(serving, return_exceptions=True)
            await tunnel.close()


@pytest.mark.asyncio
async def test_proxy_handshakes_progress_concurrently_without_blocking_control(
    tmp_path: Path,
) -> None:
    stream_ids = [f"stream_concurrent_{index}" for index in range(16)]
    async with await FakeEngine.start(tmp_path) as engine:
        engine.proxy_handshake_gate = asyncio.Event()
        client = client_for(engine, zero_rtt=False)

        async with await client.connect() as control:
            tunnel = await control.create_tunnel()
            response_tasks = [
                asyncio.create_task(
                    engine.request_proxy_connection(
                        tunnel.id,
                        stream_id,
                        timeout=3,
                    )
                )
                for stream_id in stream_ids
            ]
            observed = await asyncio.wait_for(
                asyncio.gather(
                    *(engine.observed_proxy_requests.get() for _ in stream_ids)
                ),
                timeout=2,
            )

            assert {stream_id for stream_id, _ in observed} == set(stream_ids)
            assert all(not zero_rtt for _, zero_rtt in observed)

            engine.proxy_handshake_gate.set()
            streams = await asyncio.gather(
                *(engine.next_proxy_stream() for _ in stream_ids)
            )
            responses = await asyncio.wait_for(
                asyncio.gather(*response_tasks),
                timeout=2,
            )

            assert {response.proxy_conn_rsp.stream_id for response in responses} == set(
                stream_ids
            )
            assert all(
                not response.proxy_conn_rsp.HasField("error") for response in responses
            )
            for stream in streams:
                stream.close()
            await asyncio.gather(
                *(stream.wait_closed() for stream in streams),
                return_exceptions=True,
            )


@pytest.mark.asyncio
async def test_forwarded_stream_survives_liveness_timeout(tmp_path: Path) -> None:
    server, host, port = await start_uppercase_server()
    async with (
        server,
        await FakeEngine.start(tmp_path, liveness=(1_000, 1_000)) as engine,
    ):
        control = await client_for(engine, heartbeat_interval=1.0).connect()
        tunnel = await control.create_tunnel()
        forwarding = asyncio.create_task(tunnel.forward_to(host, port))
        response_waiter = asyncio.create_task(
            engine.request_proxy_connection(tunnel.id, "draining-forward")
        )
        engine_stream = await engine.next_proxy_stream()
        response = await response_waiter
        assert not response.proxy_conn_rsp.HasField("error")
        engine_stream.write(b"before")
        await engine_stream.drain()
        assert await engine_stream.readexactly(6) == b"BEFORE"
        with pytest.raises(rstream.RstreamRuntimeError) as failure:
            await asyncio.wait_for(control.done(), timeout=1.5)
        assert failure.value.code == "ERR_RSTREAM_CONTROL_LIVENESS"
        engine_stream.write(b"after")
        await engine_stream.drain()
        assert (
            await asyncio.wait_for(
                engine_stream.readexactly(5),
                timeout=0.5,
            )
            == b"AFTER"
        )
        engine_stream.close()
        await engine_stream.wait_closed()
        await tunnel.close()
        await asyncio.gather(forwarding, return_exceptions=True)


@pytest.mark.asyncio
async def test_accepted_stream_survives_liveness_timeout(tmp_path: Path) -> None:
    async with await FakeEngine.start(tmp_path, liveness=(1_000, 1_000)) as engine:
        control = await client_for(engine, heartbeat_interval=1.0).connect()
        tunnel = await control.create_tunnel()
        response_waiter = asyncio.create_task(
            engine.request_proxy_connection(tunnel.id, "draining-accepted")
        )
        app_stream = await tunnel.accept()
        engine_stream = await engine.next_proxy_stream()
        response = await response_waiter
        assert not response.proxy_conn_rsp.HasField("error")
        engine_stream.write(b"before")
        await engine_stream.drain()
        assert await app_stream.readexactly(6) == b"before"
        with pytest.raises(rstream.RstreamRuntimeError) as failure:
            await asyncio.wait_for(control.done(), timeout=1.5)
        assert failure.value.code == "ERR_RSTREAM_CONTROL_LIVENESS"
        with pytest.raises(rstream.RstreamRuntimeError):
            await tunnel.accept()
        engine_stream.write(b"after")
        await engine_stream.drain()
        assert await app_stream.readexactly(5) == b"after"
        app_stream.write(b"return")
        await app_stream.drain()
        assert await engine_stream.readexactly(6) == b"return"
        app_stream.close()
        engine_stream.close()
        await asyncio.gather(
            app_stream.wait_closed(),
            engine_stream.wait_closed(),
            return_exceptions=True,
        )


@pytest.mark.asyncio
async def test_forwarded_stream_survives_control_transport_eof(tmp_path: Path) -> None:
    server, host, port = await start_uppercase_server()
    async with server, await FakeEngine.start(tmp_path) as engine:
        control = await client_for(engine).connect()
        tunnel = await control.create_tunnel()
        forwarding = asyncio.create_task(tunnel.forward_to(host, port))
        response_waiter = asyncio.create_task(
            engine.request_proxy_connection(tunnel.id, "eof-forward")
        )
        engine_stream = await engine.next_proxy_stream()
        response = await response_waiter
        assert not response.proxy_conn_rsp.HasField("error")
        await engine.close_control_transport()
        with pytest.raises(asyncio.IncompleteReadError):
            await asyncio.wait_for(control.done(), timeout=1)
        engine_stream.write(b"survives")
        await engine_stream.drain()
        assert (
            await asyncio.wait_for(
                engine_stream.readexactly(8),
                timeout=0.5,
            )
            == b"SURVIVES"
        )
        engine_stream.close()
        await engine_stream.wait_closed()
        await tunnel.close()
        await asyncio.gather(forwarding, return_exceptions=True)


@pytest.mark.asyncio
async def test_explicit_control_close_stops_forwarded_stream(tmp_path: Path) -> None:
    server, host, port = await start_uppercase_server()
    async with server, await FakeEngine.start(tmp_path) as engine:
        control = await client_for(engine).connect()
        tunnel = await control.create_tunnel()
        forwarding = asyncio.create_task(tunnel.forward_to(host, port))
        response_waiter = asyncio.create_task(
            engine.request_proxy_connection(tunnel.id, "hard-close-forward")
        )
        engine_stream = await engine.next_proxy_stream()
        response = await response_waiter
        assert not response.proxy_conn_rsp.HasField("error")
        await control.close()
        assert await asyncio.wait_for(engine_stream.read(), timeout=0.5) == b""
        engine_stream.close()
        await engine_stream.wait_closed()
        await asyncio.gather(forwarding, return_exceptions=True)


@pytest.mark.asyncio
async def test_protocol_failure_stops_forwarded_stream(tmp_path: Path) -> None:
    server, host, port = await start_uppercase_server()
    async with server, await FakeEngine.start(tmp_path) as engine:
        control = await client_for(engine).connect()
        tunnel = await control.create_tunnel()
        forwarding = asyncio.create_task(tunnel.forward_to(host, port))
        response_waiter = asyncio.create_task(
            engine.request_proxy_connection(tunnel.id, "protocol-close-forward")
        )
        engine_stream = await engine.next_proxy_stream()
        response = await response_waiter
        assert not response.proxy_conn_rsp.HasField("error")
        await engine.send_heartbeat(acknowledgement=1)
        with pytest.raises(rstream.ProtocolError):
            await asyncio.wait_for(control.done(), timeout=0.5)
        assert await asyncio.wait_for(engine_stream.read(), timeout=0.5) == b""
        engine_stream.close()
        await engine_stream.wait_closed()
        await asyncio.gather(forwarding, return_exceptions=True)


@pytest.mark.asyncio
async def test_control_close_closes_an_unaccepted_proxy_stream(tmp_path: Path) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        control = await client_for(engine).connect()
        tunnel = await control.create_tunnel()
        response_waiter = asyncio.create_task(
            engine.request_proxy_connection(tunnel.id, "unaccepted-stream")
        )
        engine_stream = await engine.next_proxy_stream()
        response = await response_waiter
        assert not response.proxy_conn_rsp.HasField("error")

        await control.close()

        assert await asyncio.wait_for(engine_stream.read(), timeout=0.5) == b""
        engine_stream.close()
        await engine_stream.wait_closed()


@pytest.mark.asyncio
async def test_proxy_stream_is_closed_when_tunnel_closes_during_dial(
    tmp_path: Path,
) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        engine.proxy_handshake_gate = asyncio.Event()
        async with await client_for(engine).connect() as control:
            tunnel = await control.create_tunnel()
            response_waiter = asyncio.create_task(
                engine.request_proxy_connection(tunnel.id, "closing-stream")
            )
            await asyncio.wait_for(engine.first_proxy_request.wait(), timeout=1)
            await tunnel.close()
            engine.proxy_handshake_gate.set()
            engine_stream = await engine.next_proxy_stream()
            response = await response_waiter

            assert response.proxy_conn_rsp.HasField("error")
            assert await asyncio.wait_for(engine_stream.read(), timeout=0.5) == b""
            engine_stream.close()
            await engine_stream.wait_closed()


@pytest.mark.asyncio
async def test_control_close_releases_all_concurrent_accept_waiters(
    tmp_path: Path,
) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        control = await client_for(engine).connect()
        tunnel = await control.create_tunnel()
        accept_tasks = [asyncio.create_task(tunnel.accept()) for _ in range(8)]
        await asyncio.sleep(0)

        await control.close()

        results = await asyncio.wait_for(
            asyncio.gather(*accept_tasks, return_exceptions=True),
            timeout=0.5,
        )
        assert all(
            isinstance(result, rstream.RstreamRuntimeError) for result in results
        )


@pytest.mark.asyncio
async def test_proxy_connection_can_dial_ingress_engine(tmp_path: Path) -> None:
    ca = trustme.CA()
    async with (
        await FakeEngine.start(tmp_path, name="owner", ca=ca) as owner,
        await FakeEngine.start(tmp_path, name="ingress", ca=ca) as ingress,
    ):
        client = client_for(owner, token="owner-pat", zero_rtt=False)
        async with await client.connect() as control:
            tunnel = await control.create_tunnel()
            response_waiter = asyncio.create_task(
                owner.request_proxy_connection(
                    tunnel.id,
                    "stream_direct_1",
                    proxy_endpoint=ingress.address,
                )
            )
            app_stream = await asyncio.wait_for(tunnel.accept(), timeout=1)
            ingress_stream = await ingress.next_proxy_stream()
            response = await response_waiter
            assert not response.proxy_conn_rsp.HasField("error")
            assert owner.proxy_requests == []
            assert ingress.proxy_requests == [("stream_direct_1", False)]
            assert ingress.proxy_tokens == ["stream-secret"]
            app_stream.write(b"ping")
            await app_stream.drain()
            assert await ingress_stream.readexactly(4) == b"ping"
            app_stream.close()
            ingress_stream.close()
            await asyncio.gather(
                app_stream.wait_closed(),
                ingress_stream.wait_closed(),
                return_exceptions=True,
            )


@pytest.mark.asyncio
async def test_proxy_redirect_without_stream_secret_is_rejected(tmp_path: Path) -> None:
    ca = trustme.CA()
    async with (
        await FakeEngine.start(tmp_path, name="owner", ca=ca) as owner,
        await FakeEngine.start(tmp_path, name="ingress", ca=ca) as ingress,
    ):
        client = client_for(owner)
        async with await client.connect() as control:
            tunnel = await control.create_tunnel()
            response = await owner.request_proxy_connection(
                tunnel.id,
                "stream_missing_secret",
                proxy_endpoint=ingress.address,
                include_secret=False,
            )
            assert response.proxy_conn_rsp.HasField("error")
            assert "credentials" in response.proxy_conn_rsp.error.message.value
            assert owner.proxy_requests == []
            assert ingress.proxy_requests == []


@pytest.mark.asyncio
async def test_proxy_redirect_with_empty_stream_secret_is_rejected(
    tmp_path: Path,
) -> None:
    ca = trustme.CA()
    async with (
        await FakeEngine.start(tmp_path, name="owner", ca=ca) as owner,
        await FakeEngine.start(tmp_path, name="ingress", ca=ca) as ingress,
    ):
        client = client_for(owner)
        async with await client.connect() as control:
            tunnel = await control.create_tunnel()
            response = await owner.request_proxy_connection(
                tunnel.id,
                "stream_empty_secret",
                proxy_endpoint=ingress.address,
                secret="",
            )
            assert response.proxy_conn_rsp.HasField("error")
            assert "credentials" in response.proxy_conn_rsp.error.message.value
            assert owner.proxy_requests == []
            assert ingress.proxy_requests == []


@pytest.mark.asyncio
async def test_proxy_handshake_timeout_is_reported_to_engine(
    tmp_path: Path,
) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        client = client_for(engine, operation_timeout=0.05, zero_rtt=False)

        async with await client.connect() as control:
            tunnel = await control.create_tunnel()
            engine.next_proxy_hang = True

            response = await engine.request_proxy_connection(
                tunnel.id,
                "stream_proxy_timeout",
            )

            assert response.WhichOneof("payload") == "proxy_conn_rsp"
            assert response.proxy_conn_rsp.HasField("error")
            assert "Timed out" in response.proxy_conn_rsp.error.message.value


@pytest.mark.asyncio
async def test_done_raises_when_control_transport_fails(tmp_path: Path) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        client = client_for(engine)
        control = await client.connect()

        await engine.close_control_transport()

        with pytest.raises(asyncio.IncompleteReadError):
            await asyncio.wait_for(control.done(), timeout=1)


@pytest.mark.asyncio
async def test_client_close_closes_open_control_channels(tmp_path: Path) -> None:
    async with await FakeEngine.start(tmp_path) as engine:
        client = client_for(engine)
        control = await client.connect()

        await client.close()

        assert control.closed
        await asyncio.wait_for(control.done(), timeout=1)
        await client.close()


def client_for(
    engine: FakeEngine,
    *,
    heartbeat_interval: float = 5.0,
    operation_timeout: float = 1,
    token: str | None = None,
    zero_rtt: bool = False,
) -> rstream.Client:
    return rstream.Client(
        engine=engine.address,
        heartbeat_interval=heartbeat_interval,
        no_token=token is None,
        operation_timeout=operation_timeout,
        read_config_file=False,
        token=token,
        tls=rstream.TLSOptions(
            ca_file=str(engine.ca_file),
            server_name="localhost",
        ),
        zero_rtt=zero_rtt,
    )


class FakeEngine:
    def __init__(
        self,
        server: asyncio.AbstractServer,
        address: str,
        ca_file: Path,
    ) -> None:
        self.server = server
        self.address = address
        self.ca_file = ca_file
        self.next_control_hang = False
        self.next_open_tunnel_hang = False
        self.next_close_tunnel_hang = False
        self.next_close_control_hang = False
        self.next_stream_empty_response = False
        self.next_stream_hang = False
        self.next_proxy_hang = False
        self.close_tunnel_requests = 0
        self.guest_methods: tuple[str, ...] = ()
        self.open_tunnel_requests = 0
        self.stream_requests: list[tuple[str, bool]] = []
        self.proxy_requests: list[tuple[str, bool]] = []
        self.observed_proxy_requests: asyncio.Queue[tuple[str, bool]] = asyncio.Queue()
        self.proxy_tokens: list[str | None] = []
        self.proxy_handshake_gate: asyncio.Event | None = None
        self.first_proxy_request = asyncio.Event()
        self._control_writer: asyncio.StreamWriter | None = None
        self._pending_proxy_responses: asyncio.Queue[pb.Message] = asyncio.Queue()
        self._proxy_streams: asyncio.Queue[rstream.RstreamStream] = asyncio.Queue()
        self._tunnel_sequence = 0
        self._writers: set[asyncio.StreamWriter] = set()
        self._hold_tasks: set[asyncio.Task[None]] = set()
        self._closed_event = asyncio.Event()
        self.liveness: tuple[int, int] | None = None
        self.acknowledge_heartbeats = False
        self.heartbeat_acknowledgement_delay = 0.0
        self.heartbeat_acknowledgement_offset = 0
        self.heartbeat_acknowledgement_every = 1
        self.duplicate_heartbeat_acknowledgement = False
        self.open_control_request: pb.OpenControlChannelReq | None = None
        self.heartbeats: list[pb.Heartbeat] = []
        self.observed_heartbeats: asyncio.Queue[pb.Heartbeat] = asyncio.Queue()
        self.first_heartbeat = asyncio.Event()

    @classmethod
    async def start(
        cls,
        tmp_path: Path,
        *,
        name: str = "engine",
        ca: trustme.CA | None = None,
        liveness: tuple[int, int] | None = None,
        acknowledge_heartbeats: bool = False,
        heartbeat_acknowledgement_delay: float = 0.0,
        heartbeat_acknowledgement_offset: int = 0,
        heartbeat_acknowledgement_every: int = 1,
        duplicate_heartbeat_acknowledgement: bool = False,
    ) -> FakeEngine:
        certificate_authority = ca or trustme.CA()
        cert = certificate_authority.issue_cert("localhost", "127.0.0.1")
        ca_file = tmp_path / f"{name}-ca.pem"
        cert_file = tmp_path / f"{name}-cert.pem"
        key_file = tmp_path / f"{name}-key.pem"
        certificate_authority.cert_pem.write_to_path(ca_file)
        cert.cert_chain_pems[0].write_to_path(cert_file)
        cert.private_key_pem.write_to_path(key_file)
        ssl_context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ssl_context.load_cert_chain(cert_file, key_file)
        ssl_context.set_alpn_protocols(["rstrm/1"])
        engine = cls.__new__(cls)
        server = await asyncio.start_server(
            engine._handle_connection,
            "127.0.0.1",
            0,
            ssl=ssl_context,
        )
        socket = server.sockets[0]
        host, port = socket.getsockname()[:2]
        cls.__init__(engine, server, f"{host}:{port}", ca_file)
        engine.liveness = liveness
        engine.acknowledge_heartbeats = acknowledge_heartbeats
        engine.heartbeat_acknowledgement_delay = heartbeat_acknowledgement_delay
        engine.heartbeat_acknowledgement_offset = heartbeat_acknowledgement_offset
        engine.heartbeat_acknowledgement_every = heartbeat_acknowledgement_every
        engine.duplicate_heartbeat_acknowledgement = duplicate_heartbeat_acknowledgement
        return engine

    async def __aenter__(self) -> FakeEngine:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object | None,
    ) -> None:
        await self.close()

    async def close(self) -> None:
        self._closed_event.set()
        for writer in tuple(self._writers):
            writer.close()
        await asyncio.gather(
            *(writer.wait_closed() for writer in tuple(self._writers)),
            return_exceptions=True,
        )
        for task in tuple(self._hold_tasks):
            task.cancel()
        await asyncio.gather(*self._hold_tasks, return_exceptions=True)
        self.server.close()
        await self.server.wait_closed()

    async def request_proxy_connection(
        self,
        tunnel_id: str,
        stream_id: str,
        *,
        proxy_endpoint: str | None = None,
        include_secret: bool = True,
        secret: str = "stream-secret",
        timeout: float = 1,
    ) -> pb.Message:
        writer = self._control_writer
        assert writer is not None
        message = pb.Message()
        message.proxy_conn_req.tunnel_id = tunnel_id
        message.proxy_conn_req.stream_id = stream_id
        if proxy_endpoint is not None:
            message.proxy_conn_req.proxy_endpoint.CopyFrom(
                StringValue(value=proxy_endpoint)
            )
        if include_secret:
            message.proxy_conn_req.secret.CopyFrom(StringValue(value=secret))
        await write_message(writer, message)
        return await asyncio.wait_for(
            self._pending_proxy_responses.get(),
            timeout=timeout,
        )

    async def next_proxy_stream(self) -> rstream.RstreamStream:
        return await asyncio.wait_for(self._proxy_streams.get(), timeout=1)

    async def close_control_transport(self) -> None:
        writer = self._control_writer
        assert writer is not None
        writer.close()
        with suppress(ssl.SSLError, ConnectionError):
            await writer.wait_closed()

    async def send_heartbeat(self, *, acknowledgement: int) -> None:
        writer = self._control_writer
        assert writer is not None
        message = pb.Message()
        message.heartbeat.acknowledgement = acknowledgement
        await write_message(writer, message)

    async def _handle_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        self._writers.add(writer)
        try:
            message = await read_message(reader)
            payload = message.WhichOneof("payload")
            if payload == "open_control_channel_req":
                self.open_control_request = message.open_control_channel_req
                await self._handle_control_channel(reader, writer)
                return
            if payload == "stream_req":
                await self._handle_stream(message.stream_req, reader, writer)
                return
            if payload == "proxy_req":
                await self._handle_proxy(message.proxy_req, reader, writer)
                return
        finally:
            self._writers.discard(writer)
            writer.close()
            with suppress(ssl.SSLError, ConnectionError):
                await writer.wait_closed()

    async def _handle_control_channel(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        if self._consume("next_control_hang"):
            await self._hold()
        self._control_writer = writer
        response = pb.Message()
        response.open_control_channel_rsp.ok.client_id = "cli_test"
        response.open_control_channel_rsp.ok.server_details.guest_methods.extend(
            self.guest_methods
        )
        response.open_control_channel_rsp.ok.server_details.agent.CopyFrom(
            StringValue(value="fake-engine")
        )
        if self.liveness is not None:
            interval_ms, timeout_ms = self.liveness
            response.open_control_channel_rsp.ok.liveness.heartbeat_interval_ms = (
                interval_ms
            )
            response.open_control_channel_rsp.ok.liveness.heartbeat_timeout_ms = (
                timeout_ms
            )
        await write_message(writer, response)
        while True:
            message = await read_message(reader)
            payload = message.WhichOneof("payload")
            if payload == "open_tunnel_req":
                await self._handle_open_tunnel(message.open_tunnel_req, writer)
                continue
            if payload == "close_tunnel_req":
                await self._handle_close_tunnel(message.close_tunnel_req, writer)
                continue
            if payload == "close_control_channel_req":
                await self._handle_close_control_channel(writer)
                return
            if payload == "proxy_conn_rsp":
                await self._pending_proxy_responses.put(message)
                continue
            if payload == "heartbeat":
                heartbeat = pb.Heartbeat()
                heartbeat.CopyFrom(message.heartbeat)
                self.heartbeats.append(heartbeat)
                await self.observed_heartbeats.put(heartbeat)
                self.first_heartbeat.set()
                if self.acknowledge_heartbeats:
                    if len(self.heartbeats) % self.heartbeat_acknowledgement_every != 0:
                        continue
                    if len(self.heartbeats) == 1:
                        await asyncio.sleep(self.heartbeat_acknowledgement_delay)
                    response = pb.Message()
                    response.heartbeat.acknowledgement = (
                        heartbeat.sequence + self.heartbeat_acknowledgement_offset
                    )
                    await write_message(writer, response)
                    if self.duplicate_heartbeat_acknowledgement:
                        await write_message(writer, response)
                continue

    async def _handle_open_tunnel(
        self,
        request: pb.OpenTunnelReq,
        writer: asyncio.StreamWriter,
    ) -> None:
        self.open_tunnel_requests += 1
        if self._consume("next_open_tunnel_hang"):
            return
        self._tunnel_sequence += 1
        response = pb.Message()
        response.open_tunnel_rsp.request_id = request.request_id
        if request.HasField("guest") and request.guest.emails:
            response.open_tunnel_rsp.tunnel_properties.guest_auth.value = "email"
        response.open_tunnel_rsp.tunnel_properties.id.CopyFrom(
            StringValue(value=f"tun_test_{self._tunnel_sequence}")
        )
        response.open_tunnel_rsp.tunnel_properties.type.CopyFrom(
            StringValue(value="bytestream")
        )
        if request.tunnel_properties.HasField("protocol"):
            response.open_tunnel_rsp.tunnel_properties.protocol.CopyFrom(
                request.tunnel_properties.protocol
            )
        else:
            response.open_tunnel_rsp.tunnel_properties.protocol.CopyFrom(
                StringValue(value="http")
            )
        response.open_tunnel_rsp.tunnel_properties.hostname.CopyFrom(
            StringValue(value="test.localhost")
        )
        if request.tunnel_properties.HasField("port"):
            response.open_tunnel_rsp.tunnel_properties.port.CopyFrom(
                request.tunnel_properties.port
            )
        if request.tunnel_properties.HasField("allow_cross_region_routing"):
            response.open_tunnel_rsp.tunnel_properties.allow_cross_region_routing.CopyFrom(
                request.tunnel_properties.allow_cross_region_routing
            )
        await write_message(writer, response)

    async def _handle_close_tunnel(
        self,
        request: pb.CloseTunnelReq,
        writer: asyncio.StreamWriter,
    ) -> None:
        self.close_tunnel_requests += 1
        if self._consume("next_close_tunnel_hang"):
            return
        response = pb.Message()
        response.close_tunnel_rsp.tunnel_id = request.tunnel_id
        await write_message(writer, response)

    async def _handle_close_control_channel(
        self,
        writer: asyncio.StreamWriter,
    ) -> None:
        if self._consume("next_close_control_hang"):
            await self._hold()
        response = pb.Message()
        response.close_control_channel_rsp.CopyFrom(pb.CloseControlChannelRsp())
        await write_message(writer, response)

    async def _handle_stream(
        self,
        request: pb.StreamReq,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        zero_rtt = request.HasField("zero_rtt") and request.zero_rtt.value
        self.stream_requests.append((request.tunnel_id_name, zero_rtt))
        if self._consume("next_stream_hang"):
            await self._hold()
        if not zero_rtt:
            response = pb.Message()
            if self._consume("next_stream_empty_response"):
                response.stream_rsp.CopyFrom(pb.StreamRsp())
            else:
                response.stream_rsp.stream_id = "stream_test"
            await write_message(writer, response)
        request_payload = await reader.readexactly(4)
        assert request_payload == b"ping"
        writer.write(b"PONG")
        await writer.drain()

    async def _handle_proxy(
        self,
        request: pb.ProxyReq,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        zero_rtt = request.HasField("zero_rtt") and request.zero_rtt.value
        self.proxy_requests.append((request.stream_id, zero_rtt))
        await self.observed_proxy_requests.put((request.stream_id, zero_rtt))
        self.first_proxy_request.set()
        self.proxy_tokens.append(
            request.client_details.token.value
            if request.client_details.HasField("token")
            else None
        )
        if self._consume("next_proxy_hang"):
            await self._hold()
        if self.proxy_handshake_gate is not None:
            await self.proxy_handshake_gate.wait()
        if not zero_rtt:
            response = pb.Message()
            response.proxy_rsp.CopyFrom(pb.ProxyRsp())
            await write_message(writer, response)
        await self._proxy_streams.put(rstream.RstreamStream(reader, writer))
        task = asyncio.create_task(self._hold())
        self._hold_tasks.add(task)
        task.add_done_callback(self._hold_tasks.discard)
        await task

    def _consume(self, flag: str) -> bool:
        enabled = bool(getattr(self, flag))
        setattr(self, flag, False)
        return enabled

    async def _hold(self) -> None:
        await self._closed_event.wait()
