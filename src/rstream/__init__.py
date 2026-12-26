"""Python SDK for rstream tunnels."""

from importlib import import_module
from types import ModuleType

from rstream.api import RstreamAPIClient, TokenCredentials
from rstream.client import Client
from rstream.config import ClientOptions, ResolvedClientOptions, TLSOptions
from rstream.control import ControlChannel
from rstream.credentials import (
    ApplicationCredentials,
    EngineTokenGrant,
    TurnCredentials,
    TurnRelay,
)
from rstream.engine_api import (
    ClientFilters,
    ClientInventory,
    Event,
    EventStream,
    TunnelFilters,
    TunnelInventory,
    WatchTransport,
)
from rstream.errors import (
    ConfigurationError,
    EngineError,
    ProtocolError,
    RstreamError,
    RstreamRuntimeError,
    RuntimeError,
    UnsupportedFeatureError,
)
from rstream.guest import GuestAccess, GuestGrant
from rstream.inventory import (
    ClientChanged,
    InventoryInitial,
    InventorySnapshot,
    InventoryStream,
    TunnelChanged,
    inventory_event,
)
from rstream.issuer import EngineTokenIssuer
from rstream.stable_domains import engine_hostname, generate_stable_domain
from rstream.stream import RstreamStream
from rstream.tunnel import BytestreamTunnel, format_forwarding_address
from rstream.types import (
    HTTPCORS,
    CreateTunnelOptions,
    ServerDetails,
    TunnelAuth,
    TunnelProperties,
)
from rstream.version import __version__
from rstream.webhooks import (
    WebhookEvent,
    Webhooks,
    build_headers,
    generate_signing_secret,
    sign_payload,
    verify_event,
)


def __getattr__(name: str) -> ModuleType:
    if name == "asgi":
        return import_module("rstream.asgi")
    if name == "sync":
        return import_module("rstream.sync")
    if name == "wsgi":
        return import_module("rstream.wsgi")
    raise AttributeError(f"module 'rstream' has no attribute {name!r}")


__all__ = [
    "HTTPCORS",
    "ApplicationCredentials",
    "BytestreamTunnel",
    "Client",
    "ClientChanged",
    "ClientFilters",
    "ClientInventory",
    "ClientOptions",
    "ConfigurationError",
    "ControlChannel",
    "CreateTunnelOptions",
    "EngineError",
    "EngineTokenGrant",
    "EngineTokenIssuer",
    "Event",
    "EventStream",
    "GuestAccess",
    "GuestGrant",
    "InventoryInitial",
    "InventorySnapshot",
    "InventoryStream",
    "ProtocolError",
    "ResolvedClientOptions",
    "RstreamAPIClient",
    "RstreamError",
    "RstreamRuntimeError",
    "RstreamStream",
    "RuntimeError",
    "ServerDetails",
    "TLSOptions",
    "TokenCredentials",
    "TunnelAuth",
    "TunnelChanged",
    "TunnelFilters",
    "TunnelInventory",
    "TunnelProperties",
    "TurnCredentials",
    "TurnRelay",
    "UnsupportedFeatureError",
    "WatchTransport",
    "WebhookEvent",
    "Webhooks",
    "__version__",
    "asgi",
    "build_headers",
    "engine_hostname",
    "format_forwarding_address",
    "generate_signing_secret",
    "generate_stable_domain",
    "inventory_event",
    "sign_payload",
    "sync",
    "verify_event",
    "wsgi",
]
