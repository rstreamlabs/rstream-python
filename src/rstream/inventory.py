"""Typed Engine inventory events and reconnecting snapshots."""

from __future__ import annotations

import asyncio
import random
import socket
import ssl
import time
from collections.abc import AsyncIterator, Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Literal, TypeVar, cast

from rstream.engine_api import (
    ClientInventory,
    Event,
    EventStream,
    TunnelInventory,
    _OwnedStream,
    client_inventory_from_json,
    tunnel_inventory_from_json,
)
from rstream.errors import RuntimeError

Change = Literal["created", "updated", "deleted"]


@dataclass(frozen=True)
class InventorySnapshot:
    """Visible rows, marked stale during reconnection."""

    clients: tuple[ClientInventory, ...]
    tunnels: tuple[TunnelInventory, ...]
    stale: bool = False


@dataclass(frozen=True)
class InventoryInitial:
    snapshot: InventorySnapshot


@dataclass(frozen=True)
class ClientChanged:
    change: Change
    client: ClientInventory


@dataclass(frozen=True)
class TunnelChanged:
    change: Change
    tunnel: TunnelInventory


def _invalid(message: str) -> RuntimeError:
    return RuntimeError(message, code="ERR_RSTREAM_ENGINE_API_PAYLOAD")


def _rows(body: Mapping[str, object], key: str) -> list[Mapping[str, object]]:
    rows = body.get(key)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise _invalid(f"Expected an inventory array for {key}.")
    return rows


def inventory_event(
    event: Event, *, clients: bool = True, tunnels: bool = True
) -> InventoryInitial | ClientChanged | TunnelChanged | None:
    """Decode inventory changes. Other event categories return None."""
    body = event.object
    if event.type == "state.initial":
        if body is None:
            raise _invalid("Expected an inventory snapshot.")
        return InventoryInitial(
            InventorySnapshot(
                tuple(client_inventory_from_json(row) for row in _rows(body, "clients"))
                if clients
                else (),
                tuple(tunnel_inventory_from_json(row) for row in _rows(body, "tunnels"))
                if tunnels
                else (),
            )
        )
    kind, _, action = event.type.partition(".")
    if action not in ("created", "updated", "deleted") or not (
        (kind == "client" and clients) or (kind == "tunnel" and tunnels)
    ):
        return None
    if body is None or not isinstance(body.get("id"), str) or not body["id"]:
        raise _invalid("Expected an identifier in an inventory change.")
    change = cast(Change, action)
    if kind == "client":
        return ClientChanged(change, client_inventory_from_json(body))
    return TunnelChanged(change, tunnel_inventory_from_json(body))


_T = TypeVar("_T")


def _apply(
    rows: list[_T], row: _T, change: Change, key: Callable[[_T], str | None]
) -> None:
    identity = key(row)
    for index, previous in enumerate(rows):
        if key(previous) == identity:
            if change == "deleted":
                del rows[index]
            else:
                rows[index] = row
            return
    if change != "deleted":
        rows.append(row)


def _retryable(error: Exception) -> bool:
    cause: BaseException | None = error
    seen: set[int] = set()
    while cause is not None and id(cause) not in seen:
        if isinstance(cause, ssl.SSLError):
            return False
        seen.add(id(cause))
        cause = cause.__cause__ or cause.__context__
    if isinstance(error, RuntimeError):
        return error.code == "ERR_RSTREAM_ENGINE_API_HTTP" and (
            error.details or {}
        ).get("status") in (408, 429, 500, 502, 503, 504)
    if isinstance(error, (ConnectionError, TimeoutError, socket.gaierror)):
        return True
    try:
        import httpx
    except ImportError:
        pass
    else:
        if isinstance(
            error,
            (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError),
        ):
            return True
    try:
        from websockets.exceptions import (
            ConnectionClosed,
            InvalidMessage,
            InvalidStatus,
        )
    except ImportError:
        return False
    if isinstance(error, InvalidMessage):
        # websockets wraps EOF before the upgrade response in InvalidMessage.
        return isinstance(error.__cause__, EOFError)
    if isinstance(error, InvalidStatus):
        return error.response.status_code in (408, 429, 500, 502, 503, 504)
    return isinstance(error, ConnectionClosed) and (
        error.rcvd is None or error.rcvd.code in (1000, 1001, 1006, 1011, 1012, 1013)
    )


class InventoryStream(_OwnedStream[InventorySnapshot]):
    """Async snapshot iterator owned by its client."""


async def snapshots(
    connect: Callable[[], EventStream], *, clients: bool, tunnels: bool
) -> AsyncIterator[InventorySnapshot]:
    delay = 0.25
    client_rows: list[ClientInventory] = []
    tunnel_rows: list[TunnelInventory] = []
    while True:
        current = False
        started = time.monotonic()
        try:
            async with connect() as stream:
                async for event in stream:
                    change = inventory_event(event, clients=clients, tunnels=tunnels)
                    if change is None:
                        continue
                    if isinstance(change, InventoryInitial):
                        client_rows = list(change.snapshot.clients)
                        tunnel_rows = list(change.snapshot.tunnels)
                        current = True
                    elif not current:
                        raise _invalid(
                            "Inventory changes arrived before the initial snapshot."
                        )
                    elif isinstance(change, ClientChanged):
                        _apply(
                            client_rows,
                            change.client,
                            change.change,
                            lambda row: row.get("id"),
                        )
                    else:
                        _apply(
                            tunnel_rows,
                            change.tunnel,
                            change.change,
                            lambda row: row.properties.id,
                        )
                    yield deepcopy(
                        InventorySnapshot(tuple(client_rows), tuple(tunnel_rows))
                    )
        except Exception as error:
            if not _retryable(error):
                raise
        if current:
            yield deepcopy(
                InventorySnapshot(tuple(client_rows), tuple(tunnel_rows), stale=True)
            )
        if time.monotonic() - started >= 30:
            delay = 0.25
        await asyncio.sleep(random.uniform(delay / 2, delay))
        delay = min(10, delay * 2)
