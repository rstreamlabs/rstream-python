from __future__ import annotations

import pytest

import rstream
from rstream.protocol import message_with_open_tunnel_req


@pytest.mark.parametrize(
    "until",
    [
        "2099-02-29T10:00:00Z",
        "2099-12-01T10:00Z",
        "20991201T10:00:00Z",
        "2099-12-01T10:00:00+0100",
        "2099-12-01T10:00:00+01:60",
    ],
)
def test_guest_deadlines_require_rfc3339(until: str) -> None:
    with pytest.raises(rstream.ConfigurationError):
        rstream.GuestAccess(github_org="atelier", until=until).method()
    with pytest.raises(rstream.ConfigurationError):
        rstream.GuestGrant(github_org="atelier", until=until)._scope()


@pytest.mark.parametrize(
    "until",
    [
        "2099-12-01T10:00:00Z",
        "2099-12-01T10:00:00.123+01:30",
        "2099-12-01T10:00:00.1Z",
        "2099-12-01T10:00:00.123456789-03:30",
    ],
)
def test_guest_deadline_keeps_offset_and_fraction(until: str) -> None:
    access = rstream.GuestAccess(github_org="atelier", until=until)
    assert access._wire().until == until


def test_guest_modes_and_grants() -> None:
    access = rstream.GuestAccess(password="example-only-guest-value")
    assert access.method() == "password"
    assert "example-only" not in repr(access)
    request = message_with_open_tunnel_req(
        "id", rstream.TunnelProperties(protocol="http"), access
    ).open_tunnel_req
    assert request.guest.password == access.password
    assert not request.tunnel_properties.HasField("guest_auth")
    grant = rstream.EngineTokenGrant(
        "project",
        create_tunnels=True,
        guests=rstream.GuestGrant(password=True, token_auth=True),
    )
    assert "'password': True" in str(grant._params(60))
    assert "example-only" not in str(grant._params(60))
    for invalid in (
        rstream.GuestAccess(),
        rstream.GuestAccess(password="weak"),
        rstream.GuestAccess(email_domains=("*.example.org",)),
        rstream.GuestAccess(github_org="atelier", google_workspace="example.org"),
        rstream.GuestAccess(github_org="atelier", until="2000-01-01T10:00:00Z"),
        rstream.GuestAccess(microsoft_tenant="common"),
    ):
        with pytest.raises(rstream.ConfigurationError):
            invalid.method()
    with pytest.raises(rstream.ConfigurationError):
        rstream.EngineTokenGrant(
            "project", list_tunnels=True, guests=rstream.GuestGrant(password=True)
        )


@pytest.mark.parametrize(
    "address",
    [
        "a..b@example.org",
        ".alice@example.org",
        "alice.@example.org",
        "a,b@example.org",
        "foo:bar@example.org",
        "a(b)@example.org",
        "é" * 33 + "@example.org",
        "é" * 32 + "@" + ".".join(("a" * 63, "a" * 63, "b" * 62)),
    ],
)
def test_invalid_recipient_fails_before_publication_or_delegation(address: str) -> None:
    with pytest.raises(rstream.ConfigurationError) as error:
        rstream.GuestAccess(emails=(address,)).method()
    assert address not in str(error.value)
    with pytest.raises(rstream.ConfigurationError):
        rstream.GuestGrant(emails=(address,))._scope()


def test_preserve_exact_recipients_at_utf8_byte_limits() -> None:
    domain = ".".join(("a" * 63, "a" * 63, "b" * 61))
    addresses = (
        "é" * 32 + "@" + domain,
        "review.team+demo@example.org",
        "o'neil@example.org",
    )
    assert tuple(rstream.GuestAccess(emails=addresses)._wire().emails) == addresses
    assert rstream.GuestGrant(emails=addresses)._scope()["guests"] == {
        "emails": list(addresses)
    }
