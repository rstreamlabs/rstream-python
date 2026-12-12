from __future__ import annotations

import ssl
from pathlib import Path

import pytest
import trustme
from aiohttp import web

from rstream import EngineTokenGrant, EngineTokenIssuer, RstreamRuntimeError


async def test_managed_issuer_uses_the_configured_ca_without_ambient_proxy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ca = trustme.CA()
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ca.issue_cert("localhost").configure_cert(tls)
    grant = EngineTokenGrant("project", list_tunnels=True, tunnel_fields=("id",))
    calls = []

    async def issue(request: web.Request) -> web.Response:
        calls.append(request.path)
        assert request.headers.get("Authorization") == "Bearer parent"
        assert await request.json() == grant._params(30)
        if len(calls) > 1:
            return web.Response(status=403)
        return web.json_response({"token": "child"})

    app = web.Application()
    app.router.add_post("/api/tokens", issue)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=tls)
        await site.start()
        port = runner.addresses[0][1]
        for name in (
            "RSTREAM_CLIENT_ID",
            "RSTREAM_CLIENT_SECRET",
            "RSTREAM_MTLS_CERT_FILE",
            "RSTREAM_MTLS_KEY_FILE",
        ):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("RSTREAM_CONFIG", str(tmp_path / "empty.yaml"))
        monkeypatch.setenv("RSTREAM_API_URL", f"https://localhost:{port}")
        monkeypatch.setenv("RSTREAM_AUTHENTICATION_TOKEN", "parent")
        monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("NO_PROXY", "")
        bundle = tmp_path / "roots.pem"
        trustme.CA().cert_pem.write_to_path(bundle)
        monkeypatch.setenv("SSL_CERT_FILE", str(bundle))
        issuer = await EngineTokenIssuer.from_env()
        with pytest.raises(RstreamRuntimeError, match="TLS verification failed"):
            await issuer.create_token(grant, ttl_seconds=30)
        assert calls == []

        ca.cert_pem.write_to_path(bundle)
        assert await issuer.create_token(grant, ttl_seconds=30) == "child"
        with pytest.raises(RstreamRuntimeError, match="HTTP 403"):
            await issuer.create_token(grant, ttl_seconds=30)
        assert calls == ["/api/tokens", "/api/tokens"]
    finally:
        await runner.cleanup()
