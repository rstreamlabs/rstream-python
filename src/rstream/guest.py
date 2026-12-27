"""Private publication inputs and credential-safe guest constraints."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from rstream._proto import rstream_pb2 as pb
from rstream.errors import ConfigurationError


def _invalid() -> ConfigurationError:
    return ConfigurationError(
        "Choose one guest method and a future RFC3339 deadline if needed.",
        code="ERR_RSTREAM_INVALID_TUNNEL",
    )


def _deadline(value: str) -> datetime:
    match = re.fullmatch(
        r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})"
        r"(?:\.([0-9]+))?(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
        value,
    )
    if not match:
        raise _invalid()
    timestamp, fraction, zone = match.groups("")
    # Python 3.10 needs three or six fractional digits for comparisons.
    micros = fraction[:6].ljust(6, "0")
    offset = "+00:00" if zone == "Z" else zone
    try:
        return datetime.fromisoformat(f"{timestamp}.{micros}{offset}")
    except ValueError as exc:
        raise _invalid() from exc


def _domain(value: str) -> bool:
    return (
        len(value) <= 253
        and "." in value
        and all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label.lower())
            for label in value.split(".")
        )
    )


def _valid_email(address: str) -> bool:
    local, _, domain = address.partition("@")
    if not _domain(domain) or not all(local.split(".")):
        return False
    try:
        if len(local.encode()) > 64 or len(address.encode()) > 254:
            return False
    except UnicodeEncodeError:
        return False
    return all(
        not c.isspace()
        and (not c.isascii() or c.isalnum() or c in ".!#$%&'*+-/=?^_~`{|}")
        for c in local
    )


@dataclass(frozen=True)
class _Audience:
    emails: tuple[str, ...] = field(default=(), repr=False)
    email_domains: tuple[str, ...] = field(default=(), repr=False)
    google_workspace: str | None = None
    github_org: str | None = None
    microsoft_tenant: str | None = None
    until: str | None = None

    def _method(self, password: bool) -> str:
        for values in (self.emails, self.email_domains):
            if not isinstance(values, tuple) or any(
                not isinstance(value, str) or not value.strip() for value in values
            ):
                raise _invalid()
        for value in (
            self.google_workspace,
            self.github_org,
            self.microsoft_tenant,
            self.until,
        ):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise _invalid()
        methods = [
            name
            for name, enabled in (
                ("email", bool(self.emails or self.email_domains)),
                ("google_workspace", self.google_workspace is not None),
                ("github_org", self.github_org is not None),
                ("microsoft_tenant", self.microsoft_tenant is not None),
                ("password", password),
            )
            if enabled
        ]
        if len(methods) != 1 or len(self.emails) + len(self.email_domains) > 128:
            raise _invalid()
        if any(not _valid_email(address) for address in self.emails):
            raise _invalid()
        if any(not _domain(domain) for domain in self.email_domains) or (
            self.google_workspace and not _domain(self.google_workspace)
        ):
            raise _invalid()
        if self.github_org and (
            not re.fullmatch(
                r"[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?", self.github_org.lower()
            )
            or "--" in self.github_org
        ):
            raise _invalid()
        if self.microsoft_tenant and not re.fullmatch(
            r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}",
            self.microsoft_tenant.lower(),
        ):
            raise _invalid()
        if self.until is not None and _deadline(self.until) <= datetime.now(
            timezone.utc
        ):
            raise _invalid()
        return methods[0]


@dataclass(frozen=True)
class GuestAccess(_Audience):
    """Choose one guest method for a published HTTP tunnel."""

    password: str | None = field(default=None, repr=False)

    def method(self) -> str:
        if self.password is not None and (
            not isinstance(self.password, str)
            or len(self.password.strip()) < 16
            or len(set(self.password.lower())) < 6
            or len(self.password.encode()) > 256
            or any(c in self.password for c in "\r\n\x00")
        ):
            raise _invalid()
        return self._method(self.password is not None)

    def _wire(self) -> pb.GuestAccess:
        self.method()
        return pb.GuestAccess(
            emails=self.emails,
            email_domains=self.email_domains,
            google_workspace=self.google_workspace or "",
            github_org=self.github_org or "",
            microsoft_tenant=self.microsoft_tenant or "",
            until=self.until or "",
            password=self.password or "",
        )


@dataclass(frozen=True)
class GuestGrant(_Audience):
    """Authorize a method without signing a password into a credential."""

    password: bool = False
    token_auth: bool = False

    def _scope(self) -> dict[str, object]:
        if type(self.password) is not bool or type(self.token_auth) is not bool:
            raise _invalid()
        method = self._method(self.password)
        bounds: dict[str, object] = {}
        if self.emails:
            bounds["emails"] = list(self.emails)
        if self.email_domains:
            bounds["emailDomains"] = list(self.email_domains)
        if self.google_workspace:
            bounds["googleWorkspace"] = self.google_workspace
        if self.github_org:
            bounds["githubOrg"] = self.github_org
        if self.microsoft_tenant:
            bounds["microsoftTenant"] = self.microsoft_tenant
        if self.password:
            bounds["password"] = True
        if self.until:
            bounds["until"] = self.until
        return {
            "guests": bounds,
            "filters": {"guest_auth": method, "token_auth": self.token_auth},
        }
