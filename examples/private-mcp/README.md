# Connect a standard MCP client to a private Python service

A Streamable HTTP client can call a tool on a robot without a public
endpoint or a listening port on the robot. The Python SDK passes each
private stream directly to the MCP server's ASGI application. On the
agent host, the rstream CLI provides the local HTTP endpoint.

Here the operator selects the directory where the robot records data.
The agent can ask how many bytes are free on that filesystem. The tool
takes no path and returns no filenames.

## Set up the connection

Use Python 3.11 or later. Run the commands from the repository root in
a virtual environment on each machine. For a local trial, use three
terminals on the same machine.

[Configure the robot and the CLI](../../docs/001-configuration.md) for
the same project or Engine. [Private byte streams](https://rstream.io/docs/tunnels/private-tunnels)
are available on hosted Pro and Enterprise projects and on a self-hosted
Community Edition Engine. The robot needs permission to create the tunnel.
The CLI needs permission to dial it.

## On the robot

Install the SDK from this checkout and start the service. Replace `.`
with the recording directory to measure a different volume.

```sh
python -m pip install -e ".[asgi,api]" "mcp==2.4.1"
python examples/private-mcp/main.py .
```

The service starts the MCP application, creates a private tunnel with
`publish=False` and prints a command containing its tunnel ID. Leave the
service running.

## On the agent host

Run the printed command with the [rstream CLI](https://rstream.io/download).
It has the following form, with the current ID in place of `TUNNEL_ID`.

```sh
rstream nc -L 127.0.0.1:18221 -R rstrm://TUNNEL_ID
```

Configure the MCP client for Streamable HTTP at
`http://127.0.0.1:18221/mcp`. The client needs access to the adapter's
loopback interface. The server checks this exact HTTP authority. If you
change the port, update `ADAPTER` in `main.py` and the client URL together.

To make a call with the Python MCP SDK, open another terminal on the
agent host. Only the CLI needs rstream credentials on this side.

```sh
python -m pip install "mcp==2.4.1"
python examples/private-mcp/read.py
```

Expect `Free bytes:` followed by the available space on the robot.
Stop the adapter and the service with Ctrl+C. When you restart the
service, use the new command. The client's URL stays the same.

## Access to the tool

This example uses stateless requests and JSON responses. Any process
that can reach the adapter can call the tool. Use a dedicated adapter
identity with [access limited to the intended tunnel](https://rstream.io/docs/security/fine-grained-tokens).
On a shared host, isolate the adapter and client together. If callers
need different permissions, authenticate them and authorize each call
in the MCP application.
