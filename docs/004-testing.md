# Testing

Install development dependencies:

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

Run the local validation suite:

```bash
ruff check .
ruff format --check .
mypy
pytest
python -m build
```

## Local deterministic tests

The default pytest suite does not require a real engine:

```bash
pytest tests/unit tests/integration tests/examples
```

It covers:

| Suite | Coverage |
| --- | --- |
| `tests/unit` | Config resolution, protocol framing, streams, tunnel objects, API helpers, direct ASGI and WSGI helpers, webhook signatures. |
| `tests/integration` | TLS fake engine, control-channel lifecycle, tunnel creation and close, stream handshakes, the SDK `zero_rtt` option, proxy delivery, timeout and retry behavior. |
| `tests/examples` | Syntax compilation for every example plus FastAPI, Flask, and Django receivers with valid and invalid webhook signatures. |

## Real-engine e2e

Real-engine tests are opt-in:

```bash
RSTREAM_PYTHON_E2E=1 pytest tests/e2e
```

The private-tunnel e2e matrix covers dialing by name and ID, concurrent
dials and both settings of the SDK stream-handshake `zero_rtt` option.
It also checks a direct WSGI handler and verifies that a streaming ASGI
handler sees the client disconnect after the first event.

Published HTTP tunnel checks are opt-in because they require the engine to serve
published hosts. They cover both managed local forwarding and direct ASGI
serving:

```bash
RSTREAM_PYTHON_E2E=1 \
RSTREAM_PYTHON_E2E_PUBLISHED=1 \
pytest tests/e2e
```

The published HTTPS checks verify the certificate chain and hostname of the
forwarding address. For a local engine, make sure the published hostname resolves
to the test server and appears in its certificate. Set
`RSTREAM_PYTHON_E2E_CA_FILE` to trust your test CA alongside the system roots
for these requests. The engine connection and the published address can have
different hostnames.

Published TCP checks have a separate opt-in because the project and engine must
allow published TCP tunnels and the allocated port must be reachable:

```bash
RSTREAM_PYTHON_E2E=1 \
RSTREAM_PYTHON_E2E_PUBLISHED_TCP=1 \
pytest tests/e2e
```

Set `RSTREAM_PYTHON_E2E_PUBLISHED_CONNECT_HOST` when the hostname returned by a
local engine is not directly resolvable from the test process.

When bypassing the shared rstream config file, pass explicit engine settings.
For a private CA, keep certificate verification enabled:

```bash
RSTREAM_PYTHON_E2E=1 \
RSTREAM_PYTHON_E2E_ENGINE="c.localhost.rstream.io:9443" \
RSTREAM_PYTHON_E2E_TOKEN="$RSTREAM_AUTHENTICATION_TOKEN" \
RSTREAM_PYTHON_E2E_CA_FILE="/path/to/local-ca.pem" \
pytest tests/e2e
```

Set `RSTREAM_PYTHON_E2E_SERVER_NAME` only when the certificate name intentionally
differs from the engine host. `RSTREAM_PYTHON_E2E_TLS_INSECURE=1` disables
verification on the engine connection only. Reserve it for isolated throwaway
fixtures without a trusted certificate. Published HTTPS requests always verify
the certificate and hostname.

The `zero_rtt` option tested here controls the rstream stream handshake; it does
not enable TLS 1.3 early data.

## Local self-hosted engine

Follow the [self-hosted engine guide](https://rstream.io/docs/tunnels/self-hosted)
to configure a local Engine. Replace `tests` with its selected CLI context
and run the private-tunnel checks.

```bash
RSTREAM_CONTEXT=tests RSTREAM_PYTHON_E2E=1 pytest tests/e2e
```

Add `RSTREAM_PYTHON_E2E_PUBLISHED=1` for published HTTP. Add
`RSTREAM_PYTHON_E2E_PUBLISHED_TCP=1` for published TCP when a port range
is configured. Each forwarding address must be reachable from the test process.
