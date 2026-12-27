"""Engine API access: live inventory listing and real-time event watch.

These helpers call the engine HTTP API at ``https://<engine>/api`` with the
runtime token, and stream real-time events from ``/api/sse`` or
``/api/websocket``.
"""

from __future__ import annotations

import asyncio
import json
import ssl
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Generic, Literal, TypedDict, TypeVar, cast

from rstream.config import TLSOptions, create_ssl_context
from rstream.errors import RuntimeError
from rstream.types import HTTPCORS, TunnelProperties

WatchTransport = Literal["sse", "websocket"]


@dataclass(frozen=True)
class TunnelFilters:
    """Filters accepted by :meth:`rstream.Client.list_tunnels` and tunnel watches.

    A label mapped to ``None`` matches any value for that key.
    """

    id: str | None = None
    name: str | None = None
    type: str | None = None
    status: str | None = None
    client_id: str | None = None
    user_id: str | None = None
    protocol: str | None = None
    hostname: str | None = None
    publish: bool | None = None
    http_version: str | None = None
    labels: Mapping[str, str | None] = field(default_factory=dict)
    guest_auth: str | None = None

    def to_json(self) -> dict[str, object]:
        out: dict[str, object] = {}
        for key in (
            "id",
            "name",
            "type",
            "status",
            "client_id",
            "user_id",
            "protocol",
            "hostname",
            "publish",
            "http_version",
            "guest_auth",
        ):
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        if self.labels:
            out["labels"] = dict(self.labels)
        return out


@dataclass(frozen=True)
class ClientFilters:
    """Filters accepted by :meth:`rstream.Client.list_clients` and client watches."""

    id: str | None = None
    status: str | None = None
    user_id: str | None = None
    agent: str | None = None
    channel: str | None = None
    version: str | None = None
    os: str | None = None
    arch: str | None = None
    protocol_version: str | None = None
    labels: Mapping[str, str | None] = field(default_factory=dict)

    def to_json(self) -> dict[str, object]:
        out: dict[str, object] = {}
        for key in (
            "id",
            "status",
            "user_id",
            "agent",
            "channel",
            "version",
            "os",
            "arch",
            "protocol_version",
        ):
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        if self.labels:
            out["labels"] = dict(self.labels)
        return out


class ClientInventory(TypedDict, total=False):
    """Visible Engine client fields. A projected field is absent from the dict."""

    id: str
    status: str
    user_id: str
    workspace_id: str
    project_id: str
    cluster_id: str
    endpoint: str
    plan: str
    provider: str
    region: str
    agent: str
    channel: str
    version: str
    os: str
    arch: str
    protocol_version: str
    labels: dict[str, str]


def client_inventory_from_json(row: Mapping[str, object]) -> ClientInventory:
    for key in ClientInventory.__annotations__:
        if key not in row:
            continue
        value = row[key]
        if key == "labels":
            if isinstance(value, dict) and all(
                isinstance(k, str) and isinstance(v, str) for k, v in value.items()
            ):
                continue
        elif isinstance(value, str):
            continue
        raise RuntimeError(
            f"Invalid Engine client field {key!r}.",
            code="ERR_RSTREAM_ENGINE_API_PAYLOAD",
        )
    return cast(ClientInventory, dict(row))


@dataclass(frozen=True)
class TunnelInventory:
    """One live tunnel as reported by the engine inventory."""

    properties: TunnelProperties
    status: str | None
    client_id: str | None
    raw: Mapping[str, object]


@dataclass(frozen=True)
class Event:
    """One real-time event delivered by the engine watch endpoints."""

    type: str
    id: str | None
    created_at: str | None
    user_id: str | None
    workspace_id: str | None
    project_id: str | None
    cluster_id: str | None
    raw: Mapping[str, object]
    object: Mapping[str, object] | None


def event_from_json(data: Mapping[str, object]) -> Event:
    obj = data.get("object")
    return Event(
        type=str(data.get("type", "")),
        id=_optional_str(data, "id"),
        created_at=_optional_str(data, "created_at"),
        user_id=_optional_str(data, "user_id"),
        workspace_id=_optional_str(data, "workspace_id"),
        project_id=_optional_str(data, "project_id"),
        cluster_id=_optional_str(data, "cluster_id"),
        object=obj if isinstance(obj, Mapping) else None,
        raw=data,
    )


def tunnel_inventory_from_json(data: Mapping[str, object]) -> TunnelInventory:
    return TunnelInventory(
        properties=tunnel_properties_from_json(data),
        status=_optional_str(data, "status"),
        client_id=_optional_str(data, "client_id"),
        raw=data,
    )


def tunnel_properties_from_json(data: Mapping[str, object]) -> TunnelProperties:
    labels = data.get("labels")
    cors = data.get("http_cors")
    return TunnelProperties(
        http_cors=_http_cors_from_json(cors) if isinstance(cors, Mapping) else None,
        id=_optional_str(data, "id"),
        creation_date=_optional_datetime(data, "creation_date"),
        name=_optional_str(data, "name"),
        type=_optional_str(data, "type"),  # type: ignore[arg-type]
        publish=_optional_bool(data, "publish"),
        protocol=_optional_str(data, "protocol"),  # type: ignore[arg-type]
        labels=dict(labels) if isinstance(labels, Mapping) else {},
        geo_ip=_string_tuple(data, "geo_ip"),
        trusted_ips=_string_tuple(data, "trusted_ips"),
        host=_optional_str(data, "host"),
        tls_mode=_optional_str(data, "tls_mode"),  # type: ignore[arg-type]
        tls_alpns=_string_tuple(data, "tls_alpns"),
        tls_min_version=_optional_str(data, "tls_min_version"),
        tls_ciphers=_string_tuple(data, "tls_ciphers"),
        mtls_auth=_optional_bool(data, "mtls_auth"),
        http_version=_optional_str(data, "http_version"),  # type: ignore[arg-type]
        http_use_tls=_optional_bool(data, "http_use_tls"),
        guest_auth=_optional_str(data, "guest_auth"),
        token_auth=_optional_bool(data, "token_auth"),
        rstream_auth=_optional_bool(data, "rstream_auth"),
        hostname=_optional_str(data, "hostname"),
        port=_optional_int(data, "port"),
        upstream_tls=_optional_bool(data, "upstream_tls"),
        datagram_guaranteed_delivery=_optional_bool(
            data, "datagram_guaranteed_delivery"
        ),
        allow_cross_region_routing=_optional_bool(data, "allow_cross_region_routing"),
    )


_T = TypeVar("_T")


class _OwnedStream(Generic[_T]):
    def __init__(self, source: AsyncIterator[_T]) -> None:
        self._source = source
        self._closed = False
        self._read: asyncio.Future[_T] | None = None

    def __aiter__(self) -> _OwnedStream[_T]:
        return self

    async def __anext__(self) -> _T:
        if self._closed:
            raise StopAsyncIteration
        if self._read is not None:
            raise RuntimeError(
                "Only one read may be pending on a watch.",
                code="ERR_RSTREAM_CONCURRENT_READ",
            )
        self._read = asyncio.ensure_future(anext(self._source))
        try:
            return await self._read
        finally:
            self._read = None

    async def aclose(self) -> None:
        self._closed = True
        read = self._read
        if read is not None:
            read.cancel()
            await asyncio.gather(read, return_exceptions=True)
        aclose = getattr(self._source, "aclose", None)
        if aclose is not None:
            await aclose()

    async def __aenter__(self) -> _OwnedStream[_T]:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object,
    ) -> None:
        await self.aclose()


class EventStream(_OwnedStream[Event]):
    """Single-connection event iterator. Use async with to close it on exit."""

    def __aiter__(self) -> EventStream:
        return self

    async def __aenter__(self) -> EventStream:
        return self


def watch_params_json(
    tunnels: TunnelFilters | None,
    clients: ClientFilters | None,
) -> dict[str, object] | None:
    params: dict[str, object] = {}
    if tunnels is not None:
        params["tunnels"] = tunnels.to_json()
    if clients is not None:
        params["clients"] = clients.to_json()
    return params or None


def _require_httpx() -> Any:
    try:
        import httpx
    except ImportError as error:
        raise RuntimeError(
            "Install rstreamlabs-rstream[api] to call the engine API.",
            code="ERR_RSTREAM_API_EXTRA_REQUIRED",
        ) from error
    return httpx


def _httpx_verify(tls: TLSOptions | None) -> object:
    if tls is None:
        return True
    context, _ = create_ssl_context("localhost", tls)
    context.set_alpn_protocols(["http/1.1"])
    return context


async def list_inventory(
    *,
    engine: str,
    token: str | None,
    path: str,
    params_json: Mapping[str, object] | None,
    tls: TLSOptions | None,
) -> list[Mapping[str, object]]:
    httpx = _require_httpx()
    url = f"https://{engine}/api{path}"
    query: dict[str, str] = {}
    if params_json:
        query["params"] = json.dumps(params_json)
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    async with httpx.AsyncClient(verify=_httpx_verify(tls), timeout=15) as client:
        response = await client.get(url, params=query, headers=headers)
    if response.status_code < 200 or response.status_code >= 300:
        raise RuntimeError(
            f"Engine API error {response.status_code}: {response.text}",
            code="ERR_RSTREAM_ENGINE_API_HTTP",
            details={"status": response.status_code},
        )
    value = response.json()
    if not isinstance(value, list):
        raise RuntimeError(
            "Engine API returned an unexpected payload.",
            code="ERR_RSTREAM_ENGINE_API_PAYLOAD",
        )
    if not all(isinstance(item, dict) for item in value):
        raise RuntimeError(
            "Engine inventory contains a non-object row.",
            code="ERR_RSTREAM_ENGINE_API_PAYLOAD",
        )
    return value


async def watch_events(
    *,
    engine: str,
    token: str | None,
    params_json: Mapping[str, object] | None,
    tls: TLSOptions | None,
    transport: WatchTransport,
) -> AsyncGenerator[Event, None]:
    if transport == "websocket":
        connect = _watch_websocket
    elif transport == "sse":
        connect = _watch_sse
    else:
        raise RuntimeError(
            f"Unsupported watch transport {transport!r}.",
            code="ERR_RSTREAM_WATCH_TRANSPORT",
        )
    async with aclosing(
        connect(engine=engine, token=token, params_json=params_json, tls=tls)
    ) as source:
        async for event in source:
            yield event


async def _watch_sse(
    *,
    engine: str,
    token: str | None,
    params_json: Mapping[str, object] | None,
    tls: TLSOptions | None,
) -> AsyncGenerator[Event, None]:
    httpx = _require_httpx()
    url = f"https://{engine}/api/sse"
    query: dict[str, str] = {}
    if params_json:
        query["params"] = json.dumps(params_json)
    headers = {"Accept": "text/event-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    async with (
        httpx.AsyncClient(
            verify=_httpx_verify(tls), timeout=httpx.Timeout(15, read=75)
        ) as client,
        client.stream("GET", url, params=query, headers=headers) as response,
    ):
        if response.status_code < 200 or response.status_code >= 300:
            body = (await response.aread()).decode(errors="replace")
            raise RuntimeError(
                f"Engine SSE error {response.status_code}: {body}",
                code="ERR_RSTREAM_ENGINE_API_HTTP",
                details={"status": response.status_code},
            )
        if (
            response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            != "text/event-stream"
        ):
            raise RuntimeError(
                "Expected an Engine event stream.", code="ERR_RSTREAM_EVENT_JSON"
            )
        async for payload in _sse_payloads(response.aiter_bytes()):
            event = _decode_event(payload)
            if event is not None:
                yield event


_MAX_EVENT_BYTES = 16 * 1024 * 1024


async def _sse_payloads(chunks: AsyncIterator[bytes]) -> AsyncIterator[str]:
    line = bytearray()
    data = bytearray()
    first = True
    previous_cr = False
    async for chunk in chunks:
        if not chunk:
            continue
        if previous_cr and chunk.startswith(b"\n"):
            chunk = chunk[1:]
        if not chunk:
            previous_cr = False
            continue
        previous_cr = chunk.endswith(b"\r")
        parts = chunk.replace(b"\r\n", b"\n").replace(b"\r", b"\n").split(b"\n")
        for index, part in enumerate(parts):
            if len(line) + len(part) + len(data) > _MAX_EVENT_BYTES:
                raise RuntimeError(
                    "Engine event exceeds its size limit.",
                    code="ERR_RSTREAM_EVENT_JSON",
                )
            line.extend(part)
            if index == len(parts) - 1:
                break
            if first:
                line = line.removeprefix(b"\xef\xbb\xbf")
                first = False
            if not line and data:
                yield data.decode("utf-8")
                data.clear()
            elif line == b"data" or line.startswith(b"data:"):
                data.extend(line[5:].removeprefix(b" "))
                data.extend(b"\n")
            line.clear()


async def _watch_websocket(
    *,
    engine: str,
    token: str | None,
    params_json: Mapping[str, object] | None,
    tls: TLSOptions | None,
) -> AsyncGenerator[Event, None]:
    try:
        from websockets.asyncio.client import connect as websocket_connect
    except ImportError as error:
        raise RuntimeError(
            "Install rstreamlabs-rstream[realtime] to watch events over WebSocket.",
            code="ERR_RSTREAM_REALTIME_EXTRA_REQUIRED",
        ) from error
    url = f"wss://{engine}/api/websocket"
    if params_json:
        from urllib.parse import quote

        url += f"?params={quote(json.dumps(params_json))}"
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    ssl_context: ssl.SSLContext | None = None
    verify = _httpx_verify(tls)
    if verify is False:
        ssl_context = ssl.create_default_context()
        ssl_context.check_hostname = False
        ssl_context.verify_mode = ssl.CERT_NONE
    elif isinstance(verify, ssl.SSLContext):
        ssl_context = verify

    # The Engine authority was selected for this identity. A redirect must not
    # carry the bearer token or re-use its client certificate on another host.
    class DirectConnection(websocket_connect):
        def process_redirect(self, exc: Exception) -> Exception | str:
            return exc

    if ssl_context is not None:
        connect = DirectConnection(
            url, additional_headers=headers, ssl=ssl_context, max_size=_MAX_EVENT_BYTES
        )
    else:
        connect = DirectConnection(
            url, additional_headers=headers, max_size=_MAX_EVENT_BYTES
        )
    async with connect as connection:
        async for message in connection:
            if isinstance(message, bytes):
                message = message.decode(errors="replace")
            event = _decode_event(message)
            if event is not None:
                yield event


def _decode_event(payload: str) -> Event | None:
    payload = payload.strip()
    if not payload:
        return None
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            f"Invalid event JSON: {error}",
            code="ERR_RSTREAM_EVENT_JSON",
        ) from error
    if not isinstance(data, Mapping) or not isinstance(data.get("type"), str):
        raise RuntimeError(
            "Engine event is missing its type.", code="ERR_RSTREAM_EVENT_JSON"
        )
    return event_from_json(data)


def _optional_str(data: Mapping[str, object], key: str) -> str | None:
    value = data.get(key)
    return value if isinstance(value, str) else None


def _optional_bool(data: Mapping[str, object], key: str) -> bool | None:
    value = data.get(key)
    return value if isinstance(value, bool) else None


def _optional_int(data: Mapping[str, object], key: str) -> int | None:
    value = data.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _optional_datetime(data: Mapping[str, object], key: str) -> datetime | None:
    value = data.get(key)
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _string_tuple(data: Mapping[str, object], key: str) -> tuple[str, ...]:
    value = data.get(key)
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _http_cors_from_json(data: Mapping[str, object]) -> HTTPCORS:
    return HTTPCORS(
        allowed_origins=_string_tuple(data, "allowed_origins"),
        allowed_methods=_string_tuple(data, "allowed_methods"),
        allowed_headers=_string_tuple(data, "allowed_headers"),
        exposed_headers=_string_tuple(data, "exposed_headers"),
        allow_credentials=_optional_bool(data, "allow_credentials") or False,
        max_age=_optional_int(data, "max_age") or 0,
    )
