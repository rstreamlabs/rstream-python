# Connect to private and TCP services

Choose private access when callers can use an rstream SDK or CLI. Use
public TCP when an ordinary client must connect by hostname and port, and
the application protocol provides its own encryption and authentication.

## Dial a private HTTP service

A private HTTP service can run entirely inside a Python application or
behind an existing HTTP server. In either case, the caller opens a byte
stream by tunnel name or ID and sends an HTTP request over it. The
tunnel owner and the caller both connect outbound. The owner needs
permission to create the tunnel and the caller needs permission to dial it.
[Configure each process](../001-configuration.md) for the same project or
self-hosted Engine.

### Serve FastAPI without a listening port

When the service owns the ASGI application, it can pass requests straight
to FastAPI. Neither Python process needs a listening TCP socket. The
service creates a named tunnel with `publish=False` and keeps the control
channel open while `await rstream.asgi.serve(app, tunnel)` handles requests.

Use the [private FastAPI example](https://github.com/rstreamlabs/rstream-examples/blob/main/python-fastapi-rstream-tunnel/README.md#dial-the-private-service)
from the rstream examples repository. In `python-fastapi-rstream-tunnel`,
install the dependencies from `requirements.txt` in a virtual environment.
Activate it in two terminals. Start the service in the first terminal with
`--private`. Without this flag the example requests a public HTTP endpoint.

```sh
python main.py --private
```

When `python-fastapi-demo` is ready, call it from the second terminal.

```sh
python dial_client.py --path /items/42
```

Expect HTTP 200 and a JSON response with `"item_id":42`. The client uses
`await client.dial("python-fastapi-demo")` and writes the HTTP/1.1 request
to the resulting stream. Stop the service with Ctrl+C.

An HTTP client can also open the stream on behalf of the application.
For HTTPX, a custom transport can supply an [HTTPCore network backend](https://www.encode.io/httpcore/network-backends/)
that dials a fixed tunnel for one HTTP origin. For a private MCP server
using Streamable HTTP, version 2.4.1 of the [MCP Python SDK](https://py.sdk.modelcontextprotocol.io/client/transports/)
accepts an `httpx2.AsyncClient` through the `http_client` argument to
`streamable_http_client`. The agent must be able to supply that transport.
An agent limited to public URLs cannot dial the tunnel on its own.

### Forward to an existing HTTP server

Keep the server running and forward the private tunnel to its listening
port. To try this on macOS or Linux, start a loopback service with one file:

```sh
demo_dir=$(mktemp -d)
printf 'hello through Python\n' > "$demo_dir/index.html"
python -m http.server 8000 --bind 127.0.0.1 --directory "$demo_dir"
```

In another terminal, create a private tunnel with the CLI:

```sh
rstream forward 127.0.0.1:8000 --no-publish --name python-private-http
```

When the CLI reports that the tunnel is online, dial it from the checkout.
Install the SDK as in [Getting started](../000-getting-started.md#build-and-test-the-checkout).

```sh
python examples/private-dial/main.py python-private-http
```

Expect an HTTP 200 status and `hello through Python`. The caller opens the stream by name or ID, sends an HTTP
request and reads until EOF. The tunnel carries bytes and can carry another
protocol when both endpoints speak it. Keep the loopback service and tunnel
owner running until the request completes. Then stop both with Ctrl+C.
From the origin's terminal, remove the test directory with
`rm -r -- "$demo_dir"`.

To own the server side in Python, create a tunnel with `publish=False`
and `name="python-private-http"`. Use `await tunnel.accept()` for one
connection or iterate over the tunnel in a server loop. Wrap each accepted
stream in `async with` and keep requests bounded by the protocol's own
read and write deadlines. See [connection lifecycle](002-lifecycle.md).

### Diagnose a connection that closes before the HTTP response

By default, the SDK can start sending the request before the Engine
confirms the stream. If the Engine rejects the dial, the first sign may
be an empty read or an HTTP client reporting a disconnect.

To check the dial separately, use `await client.dial(name, zero_rtt=False)`.
The call waits for the Engine to accept the stream. If the Engine
rejects it, check the `engine_code` attribute of `rstream.EngineError`.

- `3000` means the Engine could not find the tunnel. Check the name or ID
  and confirm that the service is still running on the expected Engine.
- `2030` indicates a protocol version mismatch. On a self-hosted deployment,
  [upgrade the Engine](https://rstream.io/docs/tunnels/self-hosted/operations#upgrades)
  before upgrading the SDK.

The [`zero_rtt` option](../001-configuration.md#client-and-tls-options)
controls the rstream handshake independently of TLS early data.

## Publish a TCP service

Set `publish=True` and `protocol="tcp"` when creating the tunnel.
Leave `port` unset for an ephemeral port or supply a port already reserved
by the project. The SDK can accept those connections in-process or
`await tunnel.forward_to(host, port)` to an existing service.

For SSH, forward to the loopback SSH service and connect to the printed
host and port with `ssh -p PORT USER@HOST` after replacing the values.
Verify the host key and authenticate with your usual SSH credential.
[Published TCP](https://rstream.io/docs/tunnels/tcp-tunnels) explains
availability, reservations and access policy.
