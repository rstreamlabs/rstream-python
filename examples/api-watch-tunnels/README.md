# Watch online tunnels

Install the `api` extra and select an [Engine context](../../docs/001-configuration.md)
with inventory access. From the repository root, run the example.

```sh
python examples/api-watch-tunnels/main.py
```

Start or stop a tunnel in another terminal. Each update prints the full visible list; a disconnect marks the list as last known until reconnection. Stop with Ctrl+C.
