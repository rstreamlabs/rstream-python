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


@pytest.mark.parametrize(
    ("header", "extra_claims", "local"),
    [
        ({"rstream_turn_relay_allocate": True}, {}, True),
        ({"rstream_turn_relay_allocate": True}, {"permissions": []}, False),
        ({"rstream_turn_relay_allocate": "true"}, {}, False),
        ({}, {"turn_relay_allocate": True}, False),
        ({}, {}, False),
    ],
)
async def test_pat_allocation_hint(
    header: dict[str, object],
    extra_claims: dict[str, object],
    local: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("rstream.credentials.time.time", lambda: VECTOR["now"])
    request = AsyncMock(return_value=ISSUED)
    monkeypatch.setattr("rstream.client._credential_request", request)
    claims = {
        "type": "pat",
        "token_endpoint": "token-1",
        "exp": VECTOR["now"] + 30,
        **extra_claims,
    }

    def encode(part: dict[str, object]) -> str:
        return base64.urlsafe_b64encode(json.dumps(part).encode()).decode().rstrip("=")

    async with Client(
        token=f"{encode(header)}.{encode(claims)}.proof",
        project_endpoint="project",
        api_url="https://api.example.test",
        read_config_file=False,
    ) as client:
        result = await client.create_turn_credentials(relay=RELAY, ttl_seconds=60)
    if local:
        assert result.username == f"v1:{VECTOR['now'] + 30}:pat:project:token-1"
        request.assert_not_awaited()
    else:
        assert result.username == "issued"
        request.assert_awaited_once()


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
    for malformed in ({}, {"token": "   "}, {"token": 7}):
        request.return_value = malformed
        with pytest.raises(RstreamRuntimeError, match="Missing delegated token"):
            await api.create_token(grant)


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


async def test_backend_issuer_selects_one_authority(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from rstream import EngineTokenIssuer

    request = AsyncMock(return_value={"token": "delegated"})
    monkeypatch.setattr("rstream.api._credential_request", request)
    monkeypatch.setenv("RSTREAM_CONFIG", str(tmp_path / "empty.yaml"))
    monkeypatch.setenv("RSTREAM_CLIENT_ID", VECTOR["app"]["clientId"])
    monkeypatch.setenv("RSTREAM_CLIENT_SECRET", VECTOR["app"]["clientSecret"])
    monkeypatch.delenv("RSTREAM_AUTHENTICATION_TOKEN", raising=False)
    grant = EngineTokenGrant("project_1", list_tunnels=True)
    issuer = await EngineTokenIssuer.from_env()
    token = await issuer.create_token(grant)
    payload = json.loads(decode(token.split(".")[1]))
    assert payload["resources"] == grant._params(60)["resources"]
    monkeypatch.setenv("RSTREAM_AUTHENTICATION_TOKEN", "device")
    with pytest.raises(ConfigurationError, match="one backend"):
        await EngineTokenIssuer.from_env()
    monkeypatch.delenv("RSTREAM_CLIENT_SECRET")
    with pytest.raises(ConfigurationError, match="both"):
        await EngineTokenIssuer.from_env()
    monkeypatch.delenv("RSTREAM_CLIENT_ID")
    monkeypatch.delenv("RSTREAM_API_URL", raising=False)
    monkeypatch.setenv("RSTREAM_ENGINE", "edge.test:443")
    with pytest.raises(ConfigurationError, match="RSTREAM_API_URL"):
        await EngineTokenIssuer.from_env()
    request.assert_not_awaited()
    monkeypatch.setenv("RSTREAM_API_URL", "https://managed.test")
    issuer = await EngineTokenIssuer.from_env()
    assert await issuer.create_token(grant) == "delegated"
    assert request.await_args is not None
    assert request.await_args.kwargs["payload"] == grant._params(60)
    request.assert_awaited_once()


async def test_explicit_turn_modes_do_not_fall_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = AsyncMock(return_value=ISSUED)
    monkeypatch.setattr("rstream.client._credential_request", request)
    async with Client(
        token="fixture",
        engine="p.edge.test",
        project_endpoint="p",
        api_url="https://managed.test",
        read_config_file=False,
    ) as client:
        with pytest.raises(ConfigurationError, match="Local TURN"):
            await client.create_turn_credentials(mode="local", relay=RELAY)
        request.assert_not_awaited()
        await client.create_turn_credentials(mode="engine")
        request.assert_awaited_once()
        assert request.await_args is not None
        assert (
            request.await_args.args[0]
            == "https://p.edge.test/api/turn-server/credentials"
        )
        request.reset_mock()
        request.side_effect = _Unavailable("offline")
        with pytest.raises(_Unavailable):
            await client.create_turn_credentials(mode="control_plane")
        assert request.await_args.args[0].startswith("https://managed.test/")
        request.assert_awaited_once()
    request.reset_mock()
    async with Client(
        project_endpoint="p", read_config_file=False, no_token=True
    ) as client:
        app = ApplicationCredentials(
            VECTOR["app"]["clientId"], VECTOR["app"]["clientSecret"]
        )
        with pytest.raises(ConfigurationError, match="Local TURN"):
            await client.create_turn_credentials(
                mode="local", application=app, relay=RELAY
            )
        result = await client.create_turn_credentials(
            mode="local",
            application=app,
            relay=RELAY,
            server_public_key_hex=VECTOR["app"]["serverPublicKeyHex"],
        )
        assert ":app:p:" in result.username
    request.assert_not_awaited()


@pytest.mark.parametrize("from_env", [False, True])
async def test_turn_bearer_override_does_not_inherit_the_saved_authority(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, from_env: bool
) -> None:
    for name in (
        "RSTREAM_API_URL",
        "RSTREAM_ENGINE",
        "RSTREAM_CONTEXT",
        "RSTREAM_AUTHENTICATION_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / "device.yaml"
    path.write_text("""defaults:
  context:
    name: saved
contexts:
  - name: saved
    projectEndpoint: device
    apiUrl: https://saved.example.test
""")
    monkeypatch.setenv("RSTREAM_CONFIG", str(path))
    if from_env:
        monkeypatch.setenv("RSTREAM_AUTHENTICATION_TOKEN", "device")
    request = AsyncMock(return_value=ISSUED)
    monkeypatch.setattr("rstream.client._credential_request", request)
    async with Client(token=None if from_env else "device") as client:
        with pytest.raises(ConfigurationError, match="Engine address"):
            await client.create_turn_credentials()
        request.assert_not_awaited()
        await client.create_turn_credentials(mode="control_plane")
    assert request.await_args is not None
    assert request.await_args.args[0] == (
        "https://saved.example.test/api/projects/tunnels/resolve/device/turn-server/credentials"
    )


async def test_device_context_does_not_authorize_delegation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from rstream import EngineTokenIssuer

    path = tmp_path / "device.yaml"
    for name in (
        "RSTREAM_API_URL",
        "RSTREAM_AUTHENTICATION_TOKEN",
        "RSTREAM_CLIENT_ID",
        "RSTREAM_CLIENT_SECRET",
        "RSTREAM_CONTEXT",
        "RSTREAM_ENGINE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("RSTREAM_CONFIG", str(path))
    context = """defaults:
  context:
    name: device
contexts:
  - name: device
    engine: p.example.test:443
    projectEndpoint: p
    auth:
      token:
        storage:
          kind: inline
          value: device
"""
    path.write_text(context)
    request = AsyncMock(return_value=ISSUED)
    monkeypatch.setattr("rstream.client._credential_request", request)
    with pytest.raises(ConfigurationError, match="RSTREAM_API_URL"):
        await EngineTokenIssuer.from_env()
    async with Client() as client:
        await client.create_turn_credentials()
    assert (
        request.await_args is not None
        and request.await_args.args[0]
        == "https://p.example.test:443/api/turn-server/credentials"
    )
    path.write_text(context + "    apiUrl: https://managed.example.test\n")
    await EngineTokenIssuer.from_env()
