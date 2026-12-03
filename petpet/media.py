"""Bounded input handling for message images and QQ avatars."""

import asyncio
import base64
import binascii
import ipaddress
from pathlib import Path
import socket
from urllib.parse import urlsplit
from urllib.request import url2pathname

import aiohttp
from aiohttp.helpers import is_ip_address
from yarl import URL


MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_INPUT_PIXELS = 16_000_000
_REDIRECTS = {301, 302, 303, 307, 308}


class MediaError(ValueError):
    """An input error whose message is safe to show in chat."""


class MediaLimitError(MediaError):
    """The input exceeded a byte or pixel budget."""


def _check_size(size: int, limit: int = MAX_INPUT_BYTES) -> None:
    if size > limit:
        raise MediaLimitError("图片文件超过允许的大小。")


def _public_ip(host: str) -> bool:
    address = ipaddress.ip_address(host)
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped:
            address = address.ipv4_mapped
        elif address.scope_id or address.is_site_local or address.sixtofour or address.teredo:
            return False
    return address.is_global and not address.is_multicast


def _check_url(url: URL) -> None:
    if url.scheme not in {"http", "https"} or not url.raw_host or url.user is not None:
        raise MediaError("图片链接无效或使用了不支持的协议。")
    host = url.raw_host
    try:
        allowed = _public_ip(host)
    except ValueError:
        if is_ip_address(host):
            raise MediaError("图片链接中的 IP 地址无效。") from None
        # Hostnames are checked by the resolver that supplies the connection addresses.
        return
    if not allowed:
        raise MediaError("图片链接指向受限地址。")


class PublicResolver(aiohttp.abc.AbstractResolver):
    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_UNSPEC):
        addresses = await asyncio.get_running_loop().getaddrinfo(
            host, port, family=family, type=socket.SOCK_STREAM,
        )
        records = [
            {
                "hostname": host,
                "host": address[0],
                "port": address[1],
                "family": resolved_family,
                "proto": proto,
                "flags": socket.AI_NUMERICHOST,
            }
            for resolved_family, _, proto, _, address in addresses
        ]
        if not records or any(not _public_ip(record["host"]) for record in records):
            raise MediaError("图片链接指向受限地址。")
        return records

    async def close(self) -> None:
        pass


def open_image_session() -> aiohttp.ClientSession:
    return aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(resolver=PublicResolver()),
        headers={"User-Agent": "AstrBotPetpet/1.2", "Accept-Encoding": "identity"},
        cookie_jar=aiohttp.DummyCookieJar(),
        auto_decompress=False,
        trust_env=False,
    )


async def download_image(
    url: str, *, session: aiohttp.ClientSession, timeout: float = 10.0,
    max_bytes: int = MAX_INPUT_BYTES,
) -> bytes:
    try:
        current = URL(url)
        async with asyncio.timeout(timeout):
            for _ in range(5):
                _check_url(current)
                async with session.get(current, allow_redirects=False) as response:
                    location = response.headers.get("Location")
                    if response.status in _REDIRECTS and location:
                        current = current.join(URL(location))
                        continue
                    if response.status != 200:
                        raise MediaError("图片下载失败，图片源未返回可用内容。")
                    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                        raise MediaError("图片源返回了不支持的传输编码。")
                    if response.content_length is not None:
                        _check_size(response.content_length, max_bytes)
                    data = bytearray()
                    async for chunk in response.content.iter_chunked(64 * 1024):
                        _check_size(len(data) + len(chunk), max_bytes)
                        data.extend(chunk)
                    return bytes(data)
        raise MediaError("图片链接重定向次数过多。")
    except MediaError:
        raise
    except TimeoutError as exc:
        raise MediaError("图片下载超时。") from exc
    except (TypeError, ValueError, aiohttp.ClientError, OSError) as exc:
        raise MediaError("图片下载失败，请检查图片来源。") from exc


def read_image_reference(reference: str, roots: tuple[Path, ...]) -> bytes:
    if reference.startswith(("base64://", "data:image/")):
        if reference.startswith("data:image/"):
            header, _, payload = reference.partition(",")
            if not header.endswith(";base64"):
                raise MediaError("图片编码无效。")
        else:
            payload = reference.removeprefix("base64://")
        _check_size(len(payload), (MAX_INPUT_BYTES + 2) // 3 * 4)
        try:
            data = base64.b64decode(payload, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise MediaError("图片编码无效。") from exc
        _check_size(len(data))
        return data

    try:
        if reference.startswith("file:"):
            uri = urlsplit(reference)
            if uri.netloc or uri.query or uri.fragment:
                raise MediaError("图片文件地址无效。")
            reference = url2pathname(uri.path)
        path = Path(reference).resolve(strict=True)
        if not path.is_file() or not any(path.is_relative_to(root) for root in roots):
            raise MediaError("图片文件不在允许的媒体目录中。")
        _check_size(path.stat().st_size)
        with path.open("rb") as file:
            data = file.read(MAX_INPUT_BYTES + 1)
        _check_size(len(data))
        return data
    except MediaError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise MediaError("读取图片文件失败。") from exc


async def run_image_worker(func, *args):
    """Keep the caller's processing slot occupied until its thread finishes."""
    return await wait_image_task(asyncio.create_task(asyncio.to_thread(func, *args)))


async def wait_image_task(task: asyncio.Task):
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not task.cancelled():
            task.exception()
        raise
