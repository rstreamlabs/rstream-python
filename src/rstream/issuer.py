"""Backend selection for project-scoped Engine tokens."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from rstream.api import RstreamAPIClient, TokenCredentials
from rstream.config import ClientOptions, resolve_client_options
from rstream.credentials import ApplicationCredentials, EngineTokenGrant, _invalid


@dataclass(frozen=True)
class EngineTokenIssuer:
    """Issue a grant with one application key or managed identity."""

    credentials: ApplicationCredentials | RstreamAPIClient = field(repr=False)

    @classmethod
    async def from_env(cls) -> EngineTokenIssuer:
        """Resolve the backend identity once, without contacting the Engine."""
        client_id = os.getenv("RSTREAM_CLIENT_ID")
        secret = os.getenv("RSTREAM_CLIENT_SECRET")
        bearer = os.getenv("RSTREAM_AUTHENTICATION_TOKEN", "").strip()
        if client_id is not None or secret is not None:
            if not client_id or not secret:
                raise _invalid("Set both RSTREAM_CLIENT_ID and RSTREAM_CLIENT_SECRET.")
            if (
                bearer
                or os.getenv("RSTREAM_MTLS_CERT_FILE")
                or os.getenv("RSTREAM_MTLS_KEY_FILE")
            ):
                raise _invalid("Use one backend identity.")
            return cls(ApplicationCredentials(client_id, secret))
        config = await resolve_client_options(ClientOptions())
        if not config.token or config.no_token:
            raise _invalid(
                "Token issuance requires an application key or a managed bearer."
            )
        if not config.managed_identity:
            raise _invalid("Set RSTREAM_API_URL for the bearer authorized to delegate.")
        return cls(
            RstreamAPIClient(
                api_url=config.api_url,
                control_plane_headers=config.control_plane_headers,
                credentials=TokenCredentials(config.token),
            )
        )

    async def create_token(
        self, grant: EngineTokenGrant, *, ttl_seconds: int = 60
    ) -> str:
        """Sign locally when possible, otherwise delegate the same grant."""
        if isinstance(self.credentials, ApplicationCredentials):
            return self.credentials.sign_token(grant, ttl_seconds=ttl_seconds)
        return await self.credentials.create_token(grant, ttl_seconds=ttl_seconds)
