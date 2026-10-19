"""Bounded public-URL imports with connection-time SSRF checks."""

from __future__ import annotations

import socket
from ipaddress import ip_address
from pathlib import PurePosixPath
from urllib.parse import unquote

import aiohttp
from aiohttp.abc import ResolveResult
from yarl import URL


class PublicResolver(aiohttp.resolver.ThreadedResolver):
    """Validate the actual addresses the connector will use (no DNS rebinding)."""

    async def resolve(
        self, host: str, port: int = 0, family: int = socket.AF_INET
    ) -> list[ResolveResult]:
        results = await super().resolve(host, port, family)
        if not results or any(
            not ip_address(item["host"]).is_global
            or ip_address(item["host"]).is_multicast
            for item in results
        ):
            raise ValueError("Audio imports require a public internet address")
        return results


def validate_url(value: str) -> URL:
    """Allow only plain public HTTP(S) endpoints (no credentials/odd ports)."""
    try:
        url = URL(value)
        if (
            url.scheme not in ("http", "https")
            or not url.host
            or url.user is not None
            or url.password is not None
            or url.port not in (80, 443)
        ):
            raise ValueError(
                "Use an HTTP(S) audio URL without credentials on port 80/443"
            )
        try:
            address = ip_address(url.host)
        except ValueError:
            if url.host.lower() == "localhost" or url.host.lower().endswith(".local"):
                raise ValueError(
                    "Audio imports require a public internet address"
                ) from None
        else:
            # aiohttp bypasses resolvers for IP literals.
            if not address.is_global or address.is_multicast:
                raise ValueError("Audio imports require a public internet address")
        return url
    except (TypeError, ValueError) as err:
        raise ValueError(f"Invalid audio URL: {err}") from err


async def async_download(value: str, max_bytes: int) -> tuple[str, bytes]:
    """Download at most max_bytes, with a deadline and no redirects or cookies."""
    url = validate_url(value)
    connector = aiohttp.TCPConnector(resolver=PublicResolver())
    async with (
        aiohttp.ClientSession(
            connector=connector,
            timeout=aiohttp.ClientTimeout(total=30),
            cookie_jar=aiohttp.DummyCookieJar(),
            trust_env=False,
        ) as session,
        session.get(url, allow_redirects=False) as response,
    ):
        if response.status != 200:
            raise ValueError(
                "Audio download must return HTTP 200 (redirects not followed)"
            )
        if response.content_length is not None and response.content_length > max_bytes:
            raise ValueError("Audio download exceeds the configured size limit")
        data = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            data.extend(chunk)
            if len(data) > max_bytes:
                raise ValueError("Audio download exceeds the configured size limit")
    return PurePosixPath(unquote(url.path)).name, bytes(data)
