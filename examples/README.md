# Python application examples

[Install the checkout and its example dependencies](../docs/000-getting-started.md#build-and-test-the-checkout).
Tunnel examples also require a configured project or Engine. Run commands from the
repository root unless an example gives a different directory. Framework
samples use the SDK in this checkout. Webhook receivers can be tested locally
with signed deliveries and need no Engine.

| Example | Purpose |
| --- | --- |
| [api-list-inventory](api-list-inventory) | List online clients and tunnels from a blocking program. |
| [api-watch-tunnels](api-watch-tunnels) | Maintain an online tunnel registry with asyncio. |
| [private-dial](private-dial) | Make an HTTP request through a private byte stream. |
| [private-mcp](private-mcp) | Serve a read-only tool over Streamable HTTP without opening a port on the device. Requires Python 3.11 or later and the MCP SDK. |
| [fastapi-tunnel](fastapi-tunnel) | Publish a FastAPI app through the direct ASGI helper. |
| [flask-tunnel](flask-tunnel) | Publish a Flask app through the direct WSGI helper. |
| [django-tunnel](django-tunnel) | Publish a Django app through the direct WSGI helper. |
| [forward-local-port](forward-local-port) | Publish an existing local TCP service through managed forwarding. |
| [aiohttp-local-forwarding](aiohttp-local-forwarding) | Publish an aiohttp app through managed local forwarding. |
| [webhook-receiver](webhook-receiver) | Verify webhook deliveries inside a FastAPI route. |
| [flask-webhook-receiver](flask-webhook-receiver) | Verify webhook deliveries inside a Flask route. |
| [django-webhook-receiver](django-webhook-receiver) | Verify webhook deliveries inside a Django view. |

See [HTTP applications](../docs/tunnels/000-http-applications.md) for the
server lifecycle and forwarding choices, and [private and TCP services](../docs/tunnels/001-private-and-tcp.md)
for a complete owner and caller setup. Each example explains its response and
how to stop it.
