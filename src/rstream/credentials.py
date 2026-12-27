"""Project-scoped Engine tokens and local TURN credentials for trusted services."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import ssl
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from rstream.errors import ConfigurationError, ProtocolError, RstreamRuntimeError
from rstream.guest import GuestGrant

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePrivateKey


def _invalid(message: str) -> ConfigurationError:
    return ConfigurationError(message, code="ERR_RSTREAM_CREDENTIALS")


def _reference(value: str) -> str:
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", value)
        or value == "-"
    ):
        raise _invalid("Invalid project or credential reference.")
    return value


def _seconds(value: int) -> int:
    if type(value) is not int or not 1 <= value <= 3600:
        raise _invalid(
            "Credential lifetime must be an integer between 1 and 3600 seconds."
        )
    return value


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _domain(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 253 or not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in value.split(".")
    ):
        raise _invalid("Invalid TURN domain or realm.")
    return value


_CLIENT_FIELDS = frozenset(
    [
        "id",
        "status",
        "user_id",
        "workspace_id",
        "project_id",
        "endpoint",
        "cluster_id",
        "plan",
        "provider",
        "region",
        "agent",
        "channel",
        "version",
        "os",
        "arch",
        "protocol_version",
        "labels",
    ]
)
_TUNNEL_FIELDS = frozenset(
    [
        "client_id",
        "user_id",
        "workspace_id",
        "project_id",
        "cluster_id",
        "plan",
        "provider",
        "region",
        "status",
        "id",
        "creation_date",
        "name",
        "type",
        "publish",
        "protocol",
        "labels",
        "geo_ip",
        "trusted_ips",
        "host",
        "hostname",
        "port",
        "tls_mode",
        "tls_alpns",
        "tls_min_version",
        "tls_ciphers",
        "mtls_auth",
        "http_cors",
        "http_version",
        "http_use_tls",
        "upstream_tls",
        "datagram_guaranteed_delivery",
        "token_auth",
        "rstream_auth",
        "challenge_mode",
        "guest_auth",
    ]
)


@dataclass(frozen=True)
class EngineTokenGrant:
    """Actions granted on one project. List permissions can project named fields."""

    project_id: str
    list_clients: bool = False
    list_tunnels: bool = False
    create_tunnels: bool = False
    connect_streams: bool = False
    client_fields: tuple[str, ...] = ()
    tunnel_fields: tuple[str, ...] = ()
    guests: GuestGrant | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        _reference(self.project_id)
        if self.guests is not None:
            if not self.create_tunnels or not isinstance(self.guests, GuestGrant):
                raise _invalid("Guest bounds require creation rights.")
            self.guests._scope()
        flags = (
            self.list_clients,
            self.list_tunnels,
            self.create_tunnels,
            self.connect_streams,
        )
        if not any(flags) or not all(type(flag) is bool for flag in flags):
            raise _invalid("Select at least one Engine token action.")
        for selected, fields, allowed in (
            (self.list_clients, self.client_fields, _CLIENT_FIELDS),
            (self.list_tunnels, self.tunnel_fields, _TUNNEL_FIELDS),
        ):
            if (
                (fields and not selected)
                or not isinstance(fields, tuple)
                or any(not isinstance(key, str) or key not in allowed for key in fields)
            ):
                raise _invalid("Invalid inventory field selection.")

    def _params(self, ttl_seconds: int) -> dict[str, object]:
        def selection(allowed: bool, fields: tuple[str, ...]) -> object:
            return {"select": dict.fromkeys(fields, True)} if fields else allowed

        permissions = []
        if self.list_tunnels or self.list_clients:
            permissions.append("tunnels.resources.read-only")
        if self.create_tunnels:
            permissions.append("tunnels.tunnels.create-delete")
        if self.connect_streams:
            permissions.append("tunnels.streams.create-delete")
        tunnels: dict[str, object] = {
            "list": selection(self.list_tunnels, self.tunnel_fields)
        }
        if self.create_tunnels:
            tunnels["create"] = self.guests._scope() if self.guests else True
        if self.connect_streams:
            tunnels["connect"] = True
        return {
            "expires_in": _seconds(ttl_seconds),
            "permissions": permissions,
            "resources": {
                "tunnels": {
                    "projects": [self.project_id],
                    "scopes": {
                        "clients": {
                            "list": selection(self.list_clients, self.client_fields)
                        },
                        "tunnels": tunnels,
                    },
                }
            },
        }


@dataclass(frozen=True)
class ApplicationCredentials:
    """Server-held P-521 application identity. The secret is PKCS#8 DER hex."""

    client_id: str
    client_secret: str = field(repr=False)

    def _key(self) -> EllipticCurvePrivateKey:
        try:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric import ec
        except ImportError as error:
            raise _invalid(
                "Install rstreamlabs-rstream[credentials] to use application keys."
            ) from error
        _reference(self.client_id)
        try:
            if len(self.client_secret) > 8192:
                raise ValueError("Oversized private key")
            key = serialization.load_der_private_key(
                bytes.fromhex(self.client_secret), password=None
            )
        except (ValueError, TypeError) as error:
            raise _invalid("Invalid application private key.") from error
        if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(
            key.curve, ec.SECP521R1
        ):
            raise _invalid("An ES512 application requires a P-521 EC private key.")
        return key

    def sign_token(self, grant: EngineTokenGrant, *, ttl_seconds: int = 60) -> str:
        """Sign a scoped Engine token locally without contacting either API."""
        claims = grant._params(ttl_seconds)
        del claims["expires_in"]
        return self._sign(claims, ttl_seconds)

    def _sign(self, claims: dict[str, object], ttl_seconds: int) -> str:
        key = self._key()
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec, utils

        now = int(time.time())
        payload = {
            **claims,
            "clientId": self.client_id,
            "type": "app",
            "iat": now,
            "exp": now + _seconds(ttl_seconds),
        }
        message = (
            _b64url(b'{"alg":"ES512","typ":"JWT"}')
            + "."
            + _b64url(json.dumps(payload, separators=(",", ":")).encode())
        )
        r, s = utils.decode_dss_signature(
            key.sign(message.encode("ascii"), ec.ECDSA(hashes.SHA512()))
        )
        return message + "." + _b64url(r.to_bytes(66, "big") + s.to_bytes(66, "big"))


@dataclass(frozen=True)
class TurnRelay:
    domain: str
    realm: str
    port: int = 3478
    tls_port: int = 5349

    def __post_init__(self) -> None:
        object.__setattr__(self, "domain", _domain(self.domain))
        object.__setattr__(self, "realm", _domain(self.realm))
        for port in (self.port, self.tls_port):
            if type(port) is not int or not 1 <= port <= 65535:
                raise _invalid("Invalid TURN port.")

    def _urls(self) -> tuple[str, ...]:
        return tuple(
            f"{scheme}:{self.domain}:{port}?transport={transport}"
            for scheme, port in (("turn", self.port), ("turns", self.tls_port))
            for transport in ("udp", "tcp")
        )


@dataclass(frozen=True)
class TurnCredentials:
    username: str = field(repr=False)
    credential: str = field(repr=False)
    urls: tuple[str, ...]
    ttl: int

    @classmethod
    def _parse(cls, value: object) -> TurnCredentials:
        if isinstance(value, dict):
            user, proof, urls, ttl = (
                value.get(k) for k in ("username", "credential", "urls", "ttl")
            )
            if (
                isinstance(user, str)
                and 0 < len(user) <= 512
                and isinstance(proof, str)
                and 0 < len(proof) <= 1024
                and type(ttl) is int
                and 1 <= ttl <= 3600
                and isinstance(urls, list)
                and 0 < len(urls) <= 16
                and all(
                    isinstance(url, str)
                    and 0 < len(url) <= 2048
                    and not any(ch.isspace() for ch in url)
                    and urlsplit(url).scheme in {"turn", "turns", "stun", "stuns"}
                    and urlsplit(url).path
                    for url in urls
                )
            ):
                return cls(user, proof, tuple(urls), ttl)
        raise ProtocolError(
            "Invalid TURN credential response.", code="ERR_RSTREAM_TURN_RESPONSE"
        )


def _token_segment(encoded: str, limit: int) -> dict[str, object] | None:
    if len(encoded) > limit:
        return None
    try:
        raw: object = json.loads(
            base64.b64decode(
                encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True
            )
        )
    except (ValueError, UnicodeError, RecursionError):
        return None
    return raw if isinstance(raw, dict) else None


def _pat_claims(token: str) -> dict[str, object] | None:
    parts = token.split(".", 3)
    if len(parts) != 3:
        return None
    raw = _token_segment(parts[1], 32768)
    if raw is None or raw.get("type") != "pat":
        return None
    if (
        raw.get("token_endpoint")
        and raw.get("tokendpoint")
        and raw["token_endpoint"] != raw["tokendpoint"]
    ):
        raise _invalid("Conflicting PAT token endpoints.")
    return raw


def _local_turn(
    secret: bytes,
    kind: str,
    reference: str,
    project: str,
    relay: TurnRelay,
    now: int,
    ttl: int,
) -> TurnCredentials:
    username = f"v1:{now + ttl}:{kind}:{_reference(project)}:{_reference(reference)}"
    prk = hmac.digest(relay.realm.encode(), secret, "sha256")
    key = hmac.digest(prk, f"turn-{kind}-v1".encode() + bytes([1]), "sha256")
    proof = base64.b64encode(hmac.digest(key, username.encode(), "sha256")).decode(
        "ascii"
    )
    return TurnCredentials(username, proof, relay._urls(), ttl)


def _pat_turn(
    token: str, project: str, relay: TurnRelay, ttl: int
) -> TurnCredentials | None:
    claims = _pat_claims(token)
    if claims is None:
        return None
    expiry = claims.get("exp")
    now = int(time.time())
    if type(expiry) is int and expiry <= now:
        raise _invalid("The personal access token has expired.")
    endpoint = claims.get("token_endpoint") or claims.get("tokendpoint")
    if type(expiry) is not int or not isinstance(endpoint, str):
        return None
    if "permissions" in claims:
        permissions = claims["permissions"]
        if permissions is not None and (
            not isinstance(permissions, list)
            or "turn.relay.allocate" not in permissions
        ):
            return None
    else:
        header = _token_segment(token.partition(".")[0], 4096)
        if header is None or header.get("rstream_turn_relay_allocate") is not True:
            return None
    return _local_turn(
        hashlib.sha256(token.encode()).digest(),
        "pat",
        endpoint,
        project,
        relay,
        now,
        min(_seconds(ttl), expiry - now),
    )


def _app_turn(
    app: ApplicationCredentials,
    project: str,
    relay: TurnRelay,
    ttl: int,
    public_key_hex: str,
) -> TurnCredentials:
    key = app._key()
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    try:
        if len(public_key_hex) > 8192:
            raise ValueError("Oversized public key")
        pub = serialization.load_der_public_key(bytes.fromhex(public_key_hex))
    except (ValueError, TypeError) as error:
        raise _invalid("Invalid TURN public key.") from error
    if (
        not isinstance(pub, ec.EllipticCurvePublicKey)
        or pub.curve.name != key.curve.name
    ):
        raise _invalid("TURN keys require matching EC curves.")
    return _local_turn(
        key.exchange(ec.ECDH(), pub),
        "app",
        app.client_id,
        project,
        relay,
        int(time.time()),
        _seconds(ttl),
    )


def _relay_from_metadata(data: Mapping[str, object]) -> TurnRelay | None:
    domain = data.get("turnDomain") or data.get("domain")
    realm = data.get("turnRealm")
    if not isinstance(domain, str) or not isinstance(realm, str):
        return None
    port, tls_port = data.get("turnPort", 3478), data.get("turnsPort", 5349)
    if type(port) is not int or type(tls_port) is not int:
        raise _invalid("Invalid configured TURN ports.")
    return TurnRelay(domain, realm, port, tls_port)


class _Unavailable(RstreamRuntimeError):
    """The selected credential authority is temporarily unreachable."""


async def _credential_request(
    url: str,
    *,
    payload: dict[str, object] | None = None,
    headers: Mapping[str, str] | None = None,
    verify: Any = True,
    public_key: bool = False,
    server_name: str | None = None,
) -> Any:
    from rstream.engine_api import _require_httpx

    httpx = _require_httpx()
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or parsed.query
    ):
        raise _invalid("Credential requests require an HTTPS authority.")
    # HTTPX disables environment CA lookup together with ambient proxy settings.
    # An explicit Engine TLS context always takes precedence.
    if verify is True and (bundle := os.getenv("SSL_CERT_FILE")):
        try:
            verify = ssl.create_default_context(cafile=bundle)
        except OSError as error:
            raise _invalid("Cannot load the SSL_CERT_FILE trust bundle.") from error
    limit = 8192 if public_key else 16384
    try:
        async with (
            httpx.AsyncClient(
                verify=verify, follow_redirects=False, trust_env=False, timeout=5.0
            ) as client,
            client.stream(
                "GET" if public_key else "POST",
                url,
                headers=headers,
                json=payload,
                extensions={"sni_hostname": server_name} if server_name else {},
            ) as response,
        ):
            if not 200 <= response.status_code < 300:
                kind = (
                    _Unavailable
                    if response.status_code in {502, 503, 504}
                    else RstreamRuntimeError
                )
                raise kind(
                    f"Credential authority returned HTTP {response.status_code}.",
                    code="ERR_RSTREAM_CREDENTIAL_HTTP",
                    details={"status": response.status_code},
                )
            body = bytearray()
            async for block in response.aiter_bytes(chunk_size=4096):
                if len(body) + len(block) > limit:
                    raise ProtocolError(
                        "Credential response exceeds size limit.",
                        code="ERR_RSTREAM_CREDENTIAL_RESPONSE",
                    )
                body.extend(block)
    except (httpx.NetworkError, httpx.TimeoutException) as error:
        cause: BaseException | None = error
        while cause is not None:
            if isinstance(cause, ssl.SSLError):
                raise RstreamRuntimeError(
                    "Credential authority TLS verification failed.",
                    code="ERR_RSTREAM_CREDENTIAL_TLS",
                ) from error
            cause = cause.__cause__ or cause.__context__
        raise _Unavailable(
            "Credential authority unavailable.",
            code="ERR_RSTREAM_CREDENTIAL_UNAVAILABLE",
        ) from error
    try:
        if public_key:
            return bytes(body).decode("ascii").strip()
        return json.loads(body)
    except (ValueError, UnicodeError) as error:
        raise ProtocolError(
            "Invalid credential response.", code="ERR_RSTREAM_CREDENTIAL_RESPONSE"
        ) from error
