# Choose a Python tunnel integration

A published tunnel has a forwarding address for ordinary clients. A
private tunnel is reached by name or ID through an authenticated rstream
client. The Python SDK connects to the Engine over TLS and carries byte
streams. Check [edition and protocol availability](https://rstream.io/docs/sdks)
before choosing a public entrypoint.

| I need to | Use |
| --- | --- |
| Serve HTTP directly from FastAPI, Flask or Django | The [ASGI or WSGI adapter](tunnels/000-http-applications.md#serve-fastapi-flask-or-django-in-process). |
| Keep an application server, its WebSocket handling or its worker setup | [Local forwarding](tunnels/000-http-applications.md#keep-an-existing-application-server). |
| Call a private FastAPI service without opening a listening port | [Private HTTP over ASGI](tunnels/001-private-and-tcp.md#serve-fastapi-without-a-listening-port). |
| Reach an existing HTTP server privately or publish raw TCP | The [private and TCP walkthrough](tunnels/001-private-and-tcp.md). |
| Find services and respond to changes | [Inventory and watches](tunnels/003-inventory.md). |

Use [Getting started](000-getting-started.md) to install and select a context.

## Restrict a published preview

For an HTTPS preview, request guest authentication when opening the tunnel. A compatible Engine and a project that allows guest links are required.

```python
auth = rstream.TunnelAuth(
    guest=rstream.GuestAccess(emails=("alex@example.org",)),
)
tunnel = await control.create_tunnel(protocol="http", publish=True, auth=auth)
try:
    await rstream.asgi.serve(app, tunnel)
finally:
    await tunnel.close()
```

The visitor requests a code on the guest page. The application receives only admitted requests. A WSGI server or local forwarder uses the same tunnel.

Combine `emails` with `email_domains` to allow exact addresses or exact domains.
The two lists accept up to 128 entries in total. Use plain addresses without
display names. Each address can contain up to 254 UTF-8 bytes, including up
to 64 bytes before `@`.

Alternatively select `google_workspace`, `github_org`, `microsoft_tenant` or a generated `password` obtained from a secret manager. Set `until` to a future RFC 3339 timestamp with seconds and a time zone, such as `2030-10-12T18:00:00Z`, to cap guest sessions.

Adding `token=True` to `TunnelAuth` enables an independent machine credential. An invalid token never falls back to a cookie. Account auth, mTLS and private tunnels are incompatible. The SDK raises an error if the requested method is unavailable or unconfirmed. Keep that failure visible. Do not retry with a public tunnel.

Inventory exposes `guest_auth` only. To delegate creation for a restricted domain, use `EngineTokenGrant(project_id, create_tunnels=True, guests=GuestGrant(email_domains=("example.org",)))`. Claims can be read by the token holder. A password grant carries only a boolean.

## Serve ASGI directly

`rstream.asgi.serve(app, tunnel)` applies framework routing and middleware
to HTTP/1.1 requests. Follow the [FastAPI walkthrough](tunnels/000-http-applications.md)
to start it and send a request.

### Own the application lifecycle

Start the framework's lifespan before admitting traffic. The adapter
delivers HTTP scopes. Use [the lifecycle walkthrough](tunnels/000-http-applications.md#serve-fastapi-flask-or-django-in-process)
to see how FastAPI resources stay alive until tunnel work stops.

## Serve WSGI directly

Use `rstream.wsgi.serve(app, tunnel)` for synchronous Flask and Django
applications. The [same walkthrough](tunnels/000-http-applications.md#serve-fastapi-flask-or-django-in-process)
shows how to run them and set read and body limits.

## Dial a private tunnel

To run a private API in the application process, [serve the ASGI application directly](tunnels/001-private-and-tcp.md#serve-fastapi-without-a-listening-port).
If the service already listens on a port, [forward to that port](tunnels/001-private-and-tcp.md#forward-to-an-existing-http-server).
In both cases the caller opens a stream with `await client.dial(name)`.

## Managed local forwarding

Use `tunnel.forward_to(host, port)` when an application already listens.
The [local HTTP walkthrough](tunnels/000-http-applications.md#keep-an-existing-application-server)
runs Uvicorn and the forwarder in separate terminals.

## Published TCP tunnels

Use the [TCP walkthrough](tunnels/001-private-and-tcp.md#publish-a-tcp-service)
for the ephemeral port, reservation and application-security choices.

## Discover tunnels and watch events

See [list and watch live tunnels](tunnels/003-inventory.md) for a runnable
list and a bounded workflow for observing a tunnel as it starts and stops.

## Stable viewer domains

[Reuse a stable hostname](tunnels/002-lifecycle.md) if the service should
keep the same public address across restarts.

## Connection lifecycle

[Own the tunnel lifecycle](tunnels/002-lifecycle.md) explains the separate
lifetimes of a control channel, a tunnel and its streams.

## Creation options

`control.create_tunnel` accepts keyword arguments or `CreateTunnelOptions`.
Unset optional fields are sent as unspecified and the Engine validates their
combination and project permissions. Set `publish` explicitly in applications.
Do not treat inventory-only `id`, `host` or `creation_date` as creation inputs.

| Options | Purpose and boundary |
| --- | --- |
| `name`, `labels` | Dialing/discovery identity and application metadata. A name is not a stable public hostname. |
| `publish`, `type`, `protocol` | Public entrypoint or private dial; this SDK implements bytestreams. Protocol availability still depends on the Engine/project. |
| `hostname`, `port` | Request a stable domain for eligible published protocols, or a previously reserved TCP port. Neither reserves a domain/port by itself. |
| `http_version`, `upstream_tls` | HTTP upstream mode. Use `http/1.1` for these direct adapters; a local h2c service can use forwarding. Explicit HTTP version and upstream TLS cannot conflict. HTTP/3 is rejected. |
| `token_auth`, `rstream_auth`, `challenge_mode` | Published HTTP request policy at the edge; independent of agent authentication. `auth=TunnelAuth(...)` is the grouped spelling. |
| `http_cors` | Explicit published HTTP browser-origin policy; see below. |
| `tls_mode`, `tls_min_version`, `tls_alpns`, `tls_ciphers`, `mtls_auth` | Published TLS termination/passthrough and downstream certificate policy. Passthrough leaves TLS policy to the application. |
| `trusted_ips`, `geo_ip` | Published source-address/country restrictions, enforced by the Engine. |
| `allow_cross_region_routing` | Override the cross-region routing policy for an eligible published or private tunnel. Select the client's region separately. |

Private tunnels reject public exposure/authentication options. Private protocol
inspection options are supported where the Engine accepts them; an opaque private
HTTP byte stream does not require a protocol declaration.

## HTTP CORS

Pass `http_cors=HTTPCORS(allowed_origins=("https://dashboard.example",), allowed_methods=("GET", "PUT"), allowed_headers=("Authorization",), exposed_headers=("ETag",), max_age=600)` to `create_tunnel` or `CreateTunnelOptions`. Import `HTTPCORS` from `rstream`.

CORS requires a published HTTP tunnel. Allowed origins must be explicit HTTP(S) origins without paths or wildcards. Omitted method and request-header lists use GET/HEAD/POST and Authorization/Content-Type; credentials are disabled and max age is zero by default. An absent policy preserves upstream CORS. Engine answers valid preflights before request authentication, but every actual request still requires its usual authorization. A preflight does not grant access to the upstream application.

## Find the next API

The implementation exposes the exact call signatures in
[`client.py`](../src/rstream/client.py), [`tunnel.py`](../src/rstream/tunnel.py)
and [`types.py`](../src/rstream/types.py). Use the
[example catalog](../examples/README.md) for complete programs.
