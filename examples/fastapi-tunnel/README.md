# FastAPI tunnel

Run this application's HTTP handler directly on accepted tunnel streams.
Use the [checkout environment and project setup](../../docs/000-getting-started.md#build-and-test-the-checkout).
From the repository root:

```sh
python examples/fastapi-tunnel/main.py
```

Open the printed forwarding address and expect JSON `{"status":"ok"}`. Stop with
Ctrl+C. The [HTTP applications guide](../../docs/tunnels/000-http-applications.md)
explains the `asgi` adapter and when to forward an existing server.

For a route that streams a response, read the request body before polling
`await request.is_disconnected()`. FastAPI uses the same ASGI receive
channel for request data and disconnect events.
