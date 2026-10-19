"""Public-URL security and bounded streaming without real network access."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.holiday_controller.audio_download import (
    PublicResolver,
    async_download,
    validate_url,
)


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/a.wav",
        "http://localhost/a.wav",
        "http://x.local/a.wav",
        "http://127.0.0.1/a.wav",
        "http://10.0.0.1/a.wav",
        "http://169.254.169.254/a.wav",
        "http://[::1]/a.wav",
        "http://[::ffff:127.0.0.1]/a.wav",
        "https://user:pass@example.com/a.wav",
        "https://example.com:8123/a.wav",
        "https://example.com:bad/a.wav",
        "garbage",
    ],
)
def test_unsafe_url(url):
    with pytest.raises(ValueError):
        validate_url(url)


def test_public_urls():
    assert validate_url("https://example.com/a.wav").host == "example.com"
    assert validate_url("https://8.8.8.8/a.wav").host == "8.8.8.8"


@pytest.mark.parametrize(
    "hosts,valid",
    [
        (["8.8.8.8"], True),
        (["127.0.0.1"], False),
        (["8.8.8.8", "10.0.0.1"], False),
        ([], False),
        (["::1"], False),
    ],
)
async def test_connection_time_dns_check(hosts, valid):
    results = [{"host": host} for host in hosts]
    with patch(
        "aiohttp.resolver.ThreadedResolver.resolve", new=AsyncMock(return_value=results)
    ):
        resolver = PublicResolver()
        if valid:
            assert await resolver.resolve("example.com", 443) == results
        else:
            with pytest.raises(ValueError, match="public"):
                await resolver.resolve("example.com", 443)


@pytest.mark.parametrize(
    "status,length,chunks,valid",
    [
        (200, 3, [b"abc"], True),
        (302, None, [], False),
        (404, 0, [], False),
        (200, 20, [], False),
        (200, None, [b"123456", b"78901"], False),
    ],
)
async def test_download_bounds(status, length, chunks, valid):
    async def stream(_size):
        for chunk in chunks:
            yield chunk

    response = MagicMock(status=status, content_length=length)
    response.content.iter_chunked = stream
    session = MagicMock()
    session.get.return_value.__aenter__ = AsyncMock(return_value=response)
    with patch("aiohttp.ClientSession") as factory:
        factory.return_value.__aenter__ = AsyncMock(return_value=session)
        if valid:
            assert await async_download("https://example.com/boo%20sound.wav", 10) == (
                "boo sound.wav",
                b"abc",
            )
        else:
            with pytest.raises(ValueError):
                await async_download("https://example.com/a.wav", 10)
        session.get.assert_called_once()
        assert session.get.call_args.kwargs["allow_redirects"] is False
        # Close the real connector even though the session is mocked.
        await factory.call_args.kwargs["connector"].close()
