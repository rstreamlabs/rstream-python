import asyncio
from contextlib import suppress

import rstream


async def main() -> None:
    async with (
        rstream.Client.from_env() as client,
        client.watch_inventory(
            tunnels=rstream.TunnelFilters(status="online")
        ) as stream,
    ):
        async for snapshot in stream:
            print(
                "last known" if snapshot.stale else "current",
                len(snapshot.tunnels),
                flush=True,
            )
            for tunnel in snapshot.tunnels:
                print(" ", tunnel.properties.id, tunnel.properties.name, flush=True)


with suppress(KeyboardInterrupt):
    asyncio.run(main())
