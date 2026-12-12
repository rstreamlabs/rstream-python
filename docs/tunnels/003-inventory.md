# List and watch live tunnels

Use inventory when a service needs to find tunnel addresses or refresh its
view as tunnels change. This is the Engine API for a selected project or
direct Engine. It uses a separate HTTP connection from the agent that owns
a tunnel.

## List and watch from one client

Install the API extra and use a [context](../001-configuration.md) that can
list and watch tunnels visible to your application. On a managed project,
the credential needs the read-only tunnel resources permission and a tunnel
list scope for the demo tunnel. Include `id` if the scope restricts fields.
The Engine sends replacement snapshots when the projection omits `id`.

```sh
python -m pip install "rstreamlabs-rstream[api]"
```

Save this as `watch_tunnels.py`:

```python
import asyncio
from contextlib import suppress

import rstream


async def main() -> None:
    async with rstream.Client.from_env() as client:
        for entry in await client.list_tunnels():
            print(entry.properties.id, entry.status, flush=True)
        async with client.watch_inventory(
            tunnels=rstream.TunnelFilters(status="online")
        ) as snapshots:
            async for snapshot in snapshots:
                print("last known" if snapshot.stale else "current", flush=True)
                for entry in snapshot.tunnels:
                    print(entry.properties.id, entry.properties.name, flush=True)


with suppress(KeyboardInterrupt):
    asyncio.run(main())
```

Run `python watch_tunnels.py`. While it is running, start and stop
a [sample tunnel](000-http-applications.md) in a second terminal
using the same project. Each update contains the complete visible list.
On disconnection the previous list is marked stale until the next Engine
snapshot. The script closes the subscription on Ctrl+C.

Use `clients=rstream.ClientFilters(status="online")` to follow clients, or
pass both filters to follow both categories. The list methods accept
`filters` and an optional `limit`. For individual events, use `client.watch()`
and `rstream.inventory_event(event)` to decode inventory changes.

A blocking program can use [the synchronous list example](../../examples/api-list-inventory)
and `rstream.sync.InventoryClient.watch_inventory()`. In asyncio services, use
[the async watch example](../../examples/api-watch-tunnels).

The default transport is server-sent events. Install the `realtime` extra
and use `transport="websocket"` if the application requires WebSockets.
The SDK also supports [certificate-based inventory and watches](../001-configuration.md#engine-http-access-with-certificates)
on Engines configured for that access.
