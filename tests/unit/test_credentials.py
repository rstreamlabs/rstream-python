from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

from rstream import (
    ApplicationCredentials,
    Client,
    ConfigurationError,
    EngineTokenGrant,
    RstreamAPIClient,
    RstreamRuntimeError,
    TokenCredentials,
    TurnRelay,
)
from rstream.credentials import _Unavailable

VECTOR = json.loads((Path(__file__).parent / "fixtures/local-turn-v1.json").read_text())
RELAY = TurnRelay(VECTOR["domain"], VECTOR["realm"])
ISSUED = {
    "username": "issued",
    "credential": "proof",
    "urls": ["turn:relay.example.test:3478"],
    "ttl": 600,
}


def decode(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def test_scoped_local_token_is_independently_verifiable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("rstream.credentials.time.time", lambda: VECTOR["now"])
    app = ApplicationCredentials(
        VECTOR["app"]["clientId"], VECTOR["app"]["clientSecret"]
    )
    grant = EngineTokenGrant(
        "project_1", list_tunnels=True, tunnel_fields=("id", "name")
    )
    header, payload, signature = app.sign_token(grant, ttl_seconds=17).split(".")
    actual = decode(signature)
    key = serialization.load_der_private_key(
        bytes.fromhex(app.client_secret), password=None
    )
    assert isinstance(key, ec.EllipticCurvePrivateKey)
    der = utils.encode_dss_signature(
        int.from_bytes(actual[:66], "big"), int.from_bytes(actual[66:], "big")
    )
    key.public_key().verify(
        der, (header + "." + payload).encode(), ec.ECDSA(hashes.SHA512())
    )
    assert json.loads(decode(header))["alg"] == "ES512" and len(actual) == 132
    claims = json.loads(decode(payload))
    assert claims["exp"] == claims["iat"] + 17
    assert claims["permissions"] == ["tunnels.resources.read-only"]
    assert claims["resources"]["tunnels"] == {
        "projects": ["project_1"],
        "scopes": {
            "clients": {"list": False},
            "tunnels": {"list": {"select": {"id": True, "name": True}}},
        },
    }
    assert app.client_secret not in repr(app)
    with pytest.raises(ConfigurationError):
        EngineTokenGrant("project_1", list_tunnels=True, tunnel_fields=("invented",))
    with pytest.raises(ConfigurationError):
        app.sign_token(grant, ttl_seconds=3601)


@pytest.mark.parametrize("kind", ["pat", "app"])
async def test_offline_vectors(kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("rstream.credentials.time.time", lambda: VECTOR["now"])
    request = AsyncMock(side_effect=AssertionError("unexpected network call"))
    monkeypatch.setattr("rstream.client._credential_request", request)
    app = (
        None
        if kind == "pat"
        else ApplicationCredentials(
            VECTOR["app"]["clientId"], VECTOR["app"]["clientSecret"]
        )
    )
    client = Client(
        project_endpoint=VECTOR["projectEndpoint"],
        token=VECTOR["pat"]["token"] if kind == "pat" else None,
        read_config_file=False,
    )
    got = await client.create_turn_credentials(
        relay=RELAY,
        application=app,
        server_public_key_hex=VECTOR["app"]["serverPublicKeyHex"] if app else None,
        ttl_seconds=VECTOR["ttl"],
    )
    assert (got.username, got.credential) == (
        VECTOR[kind]["username"],
        VECTOR[kind]["credential"],
    )
    assert got.urls[0] == f"turn:{RELAY.domain}:3478?transport=udp"
    request.assert_not_awaited()


async def test_engine_address_alone_cannot_identify_local_turn_project(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("rstream.credentials.time.time", lambda: VECTOR["now"])
    request = AsyncMock(return_value=ISSUED)
    monkeypatch.setattr("rstream.client._credential_request", request)
    async with Client(
        token=VECTOR["pat"]["token"], engine="127.0.0.1:9443", read_config_file=False
    ) as client:
        result = await client.create_turn_credentials(relay=RELAY)
    assert result.username == "issued"
    assert request.await_args is not None
    assert request.await_args.args == (
        "https://127.0.0.1:9443/api/turn-server/credentials",
    )


async def test_engine_only_and_managed_authority_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = AsyncMock(return_value=ISSUED)
    monkeypatch.setattr("rstream.client._credential_request", request)
    client = Client(token="fixture", engine="p.engine.test", read_config_file=False)
    await client.create_turn_credentials()
    assert request.await_args is not None
    assert (
        request.await_args.args[0]
        == "https://p.engine.test/api/turn-server/credentials"
    )
    managed = Client(
        token="fixture",
        api_url="https://managed.test",
        engine="p.engine.test",
        project_endpoint="p",
        read_config_file=False,
    )
    request.reset_mock()
    request.side_effect = [_Unavailable("offline"), ISSUED]
    await managed.create_turn_credentials()
    assert [c.args[0] for c in request.await_args_list] == [
        "https://managed.test/api/projects/tunnels/resolve/p/turn-server/credentials",
        "https://p.engine.test/api/turn-server/credentials",
    ]
    request.reset_mock()
    request.side_effect = RstreamRuntimeError("forbidden", details={"status": 403})
    with pytest.raises(RstreamRuntimeError, match="forbidden"):
        await managed.create_turn_credentials()
    assert request.await_count == 1
    request.reset_mock()
    with pytest.raises(ConfigurationError, match="match"):
        await Client(
            engine="other.test",
            project_endpoint="p",
            token="fixture",
            read_config_file=False,
        ).create_turn_credentials()
    request.assert_not_awaited()


async def test_delegation_has_explicit_project_and_permissions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = AsyncMock(return_value={"token": "child"})
    monkeypatch.setattr("rstream.api._credential_request", request)
    api = RstreamAPIClient(
        api_url="https://managed.test", credentials=TokenCredentials("parent")
    )
    grant = EngineTokenGrant("project_1", list_clients=True)
    assert await api.create_token(grant, ttl_seconds=30) == "child"
    assert request.await_args is not None
    assert request.await_args.args == ("https://managed.test/api/tokens",)
    params = request.await_args.kwargs
    assert params["headers"] == {"Authorization": "Bearer parent"}
    assert params["payload"] == grant._params(30)


async def test_close_cancels_pending_credential_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered = asyncio.Event()

    async def pending(*args: object, **kwargs: object) -> None:
        entered.set()
        await asyncio.Future()

    monkeypatch.setattr("rstream.client._credential_request", pending)
    client = Client(token="test", engine="p.engine.test", read_config_file=False)
    task = asyncio.create_task(client.create_turn_credentials())
    await asyncio.wait_for(entered.wait(), 1)
    await asyncio.wait_for(client.close(), 1)
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_cached_project_relay_avoids_extra_managed_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rstream.api import TunnelsProject

    monkeypatch.setattr("rstream.credentials.time.time", lambda: VECTOR["now"])
    project = TunnelsProject(
        "p",
        VECTOR["projectEndpoint"],
        None,
        VECTOR["domain"],
        443,
        "global",
        turn_metadata={"domain": VECTOR["domain"], "turnRealm": VECTOR["realm"]},
    )
    resolve = AsyncMock(return_value=project)
    monkeypatch.setattr("rstream.api.RstreamAPIClient.resolve_tunnels_project", resolve)
    request = AsyncMock(side_effect=AssertionError("unexpected issuance"))
    monkeypatch.setattr("rstream.client._credential_request", request)
    client = Client(
        project_endpoint=project.endpoint,
        token=VECTOR["pat"]["token"],
        read_config_file=False,
    )
    await client._resolve_engine(await client._get_resolved())
    got = await client.create_turn_credentials(ttl_seconds=VECTOR["ttl"])
    assert got.credential == VECTOR["pat"]["credential"]
    resolve.assert_awaited_once()
    request.assert_not_awaited()


async def test_keyring_unavailable_can_issue_bad_key_is_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = ApplicationCredentials(
        VECTOR["app"]["clientId"], VECTOR["app"]["clientSecret"]
    )
    client = Client(
        project_endpoint=VECTOR["projectEndpoint"],
        read_config_file=False,
        api_url="https://managed.test",
    )
    request = AsyncMock(side_effect=[_Unavailable("offline"), ISSUED])
    monkeypatch.setattr("rstream.client._credential_request", request)
    assert (
        await client.create_turn_credentials(application=app, relay=RELAY)
    ).username == "issued"
    assert request.await_args_list[0].kwargs == {"public_key": True}
    token = request.await_args_list[1].kwargs["headers"]["Authorization"].split()[1]
    assert json.loads(decode(token.split(".")[1]))["permissions"] == [
        "turn.credentials.create"
    ]
    request.reset_mock()
    request.side_effect = None
    with pytest.raises(ConfigurationError):
        await client.create_turn_credentials(
            application=app, relay=RELAY, server_public_key_hex="00"
        )
    request.assert_not_awaited()
