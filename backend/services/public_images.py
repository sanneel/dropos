"""Fetching images from addresses we do not control."""

import asyncio
import ipaddress
from typing import Optional
from urllib.parse import urljoin, urlparse

import httpx
from fastapi import HTTPException

_MAX_BYTES = 15 * 1024 * 1024
transport: Optional[httpx.AsyncBaseTransport] = None  # tests put an httpx.MockTransport here


async def _is_private(url: str) -> bool:
    host = urlparse(url).hostname
    if not host:
        return True
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, None)
    except OSError:
        return True
    return any(not ipaddress.ip_address(addr[4][0]).is_global for addr in found)


async def fetch(url: str, timeout: int = 15) -> tuple[bytes, str]:
    """Returns the bytes and content type. Follows at most 3 redirects and refuses
    any hop that is not http(s) or leads to a private address."""
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, transport=transport) as client:
        for _ in range(4):
            if urlparse(url).scheme not in ("http", "https"):
                raise HTTPException(400, "Only http(s) URLs are allowed")
            if transport is None and await _is_private(url):
                raise HTTPException(403, "Access to private IP addresses is forbidden")
            async with client.stream("GET", url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.1688.com/"}) as r:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    url = urljoin(url, r.headers["location"])
                    continue
                if r.status_code != 200:
                    raise HTTPException(502 if r.status_code >= 500 else 404, "Fetch failed")
                kind = r.headers.get("content-type", "").split(";")[0].strip().lower()
                if not kind.startswith("image/"):
                    raise HTTPException(415, "URL does not point to an image")
                data = b""
                async for chunk in r.aiter_bytes():
                    data += chunk
                    if len(data) > _MAX_BYTES:
                        raise HTTPException(413, "Image is too large")
                return data, kind
    raise HTTPException(502, "Too many redirects")
