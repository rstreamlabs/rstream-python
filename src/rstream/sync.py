"""Blocking Engine inventory for applications that do not run an asyncio event loop."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator, Mapping

from rstream.client import Client
from rstream.config import TLSOptions
from rstream.engine_api import (
    ClientFilters,
    ClientInventory,
    TunnelFilters,
    TunnelInventory,
    WatchTransport,
)
from rstream.inventory import InventorySnapshot, InventoryStream


class InventoryClient:
    """Owns an Engine client and event loop on the thread entering the context."""

    def __init__(
        self,
        *,
        engine: str | None = None,
        token: str | None = None,
        tls: TLSOptions | None = None,
        context: str | None = None,
        config_path: str | None = None,
        api_url: str | None = None,
        project_endpoint: str | None = None,
        region: str | None = None,
        control_plane_headers: Mapping[str, str] | None = None,
        read_config_file: bool = True,
    ) -> None:
        self._client = Client(
            engine=engine,
            token=token,
            tls=tls,
            context=context,
            config_path=config_path,
            api_url=api_url,
            project_endpoint=project_endpoint,
            region=region,
            control_plane_headers=control_plane_headers,
            read_config_file=read_config_file,
        )
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: int | None = None
        self._closed = False

    def __enter__(self) -> InventoryClient:
        if self._closed or self._loop is not None:
            raise RuntimeError("The inventory client context has already been entered.")
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise RuntimeError("Use rstream.Client from an asyncio event loop.")
        self._thread = threading.get_ident()
        self._loop = asyncio.new_event_loop()
        return self

    def _active_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None or threading.get_ident() != self._thread:
            raise RuntimeError(
                "Use the inventory client inside its context on the owning thread."
            )
        return self._loop

    def list_clients(
        self, *, filters: ClientFilters | None = None, limit: int | None = None
    ) -> list[ClientInventory]:
        return self._active_loop().run_until_complete(
            self._client.list_clients(filters=filters, limit=limit)
        )

    def list_tunnels(
        self, *, filters: TunnelFilters | None = None, limit: int | None = None
    ) -> list[TunnelInventory]:
        return self._active_loop().run_until_complete(
            self._client.list_tunnels(filters=filters, limit=limit)
        )

    def watch_inventory(
        self,
        *,
        tunnels: TunnelFilters | None = None,
        clients: ClientFilters | None = None,
        transport: WatchTransport = "sse",
    ) -> InventoryWatch:
        self._active_loop()
        return InventoryWatch(
            self,
            self._client.watch_inventory(
                tunnels=tunnels, clients=clients, transport=transport
            ),
        )

    def close(self) -> None:
        if self._closed:
            return
        loop = self._active_loop()
        try:
            loop.run_until_complete(self._client.close())
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.run_until_complete(loop.shutdown_default_executor())
        finally:
            loop.close()
            self._loop = None
            self._closed = True

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object,
    ) -> None:
        self.close()


class InventoryWatch(Iterator[InventorySnapshot]):
    """Blocking inventory iterator on the owning client's thread."""

    def __init__(self, owner: InventoryClient, stream: InventoryStream) -> None:
        self._owner = owner
        self._stream = stream

    def __next__(self) -> InventorySnapshot:
        try:
            return self._owner._active_loop().run_until_complete(anext(self._stream))
        except StopAsyncIteration:
            raise StopIteration from None

    def close(self) -> None:
        if not self._owner._closed:
            self._owner._active_loop().run_until_complete(self._stream.aclose())

    def __enter__(self) -> InventoryWatch:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object,
    ) -> None:
        self.close()
