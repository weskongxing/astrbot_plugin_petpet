"""QQ 头像获取与内存缓存模块。

提供基于 QQ 号或图片 URL 的异步头像拉取、体积限制流式下载、
第一帧提取与等比缩放、以及线程安全的 TTL + LRU 缓存。
"""

from collections import OrderedDict
import io
import logging
import threading
import time
from typing import Optional, Tuple
import aiohttp
from PIL import Image

from .media import (
    MAX_INPUT_BYTES,
    MAX_INPUT_PIXELS,
    MediaError,
    MediaLimitError,
    download_image,
    open_image_session,
    run_image_worker,
)

__all__ = [
    "fetch_avatar_by_qq",
    "fetch_image_bytes",
    "to_rgba_image",
    "AvatarCache",
    "fetch_avatar_image",
]

logger = logging.getLogger("petpet.avatar")

DEFAULT_MAX_BYTES = MAX_INPUT_BYTES


async def fetch_image_bytes(
    url: str,
    timeout: float = 10.0,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> Optional[bytes]:
    """下载指定 URL 的图片二进制数据。

    仅允许 http 与 https 协议，设置 User-Agent 与超时时间。
    采用流式读取，当响应体体积超过 max_bytes 时立刻中止并返回 None。
    非 200 响应或发生异常时返回 None，不抛出异常。

    Args:
        url: 图片资源 URL。
        timeout: 请求超时时间（秒）。
        max_bytes: 允许下载的最大字节数（默认 8MB）。

    Returns:
        成功返回图片字节流，失败返回 None。
    """
    try:
        async with open_image_session() as session:
            return await download_image(url, session=session, timeout=timeout, max_bytes=max_bytes)
    except MediaError as exc:
        logger.warning("%s", exc)
        return None


async def fetch_avatar_by_qq(
    qq: str,
    size: int = 640,
    timeout: float = 10.0,
) -> Optional[bytes]:
    """根据 QQ 号拉取头像原始字节流。

    依次尝试 q1.qlogo.cn 与 q2.qlogo.cn，任一个返回 200 且内容长度大于 100 字节即返回其字节流。
    校验 qq 必须为 5-12 位的纯数字字符串，不符合时直接返回 None。
    失败一律返回 None，不抛出异常。

    Args:
        qq: QQ 号码字符串。
        size: 头像规格尺寸（默认 640）。
        timeout: 请求超时时间（秒）。

    Returns:
        成功返回头像图片原始字节，失败返回 None。
    """
    try:
        async with open_image_session() as session:
            return await _download_qq(qq, size, session, timeout)
    except MediaError as exc:
        logger.warning("%s", exc)
        return None


async def _download_qq(
    qq: str, size: int, session: aiohttp.ClientSession, timeout: float = 10.0,
) -> bytes:
    if not isinstance(qq, str) or not qq.isascii() or not qq.isdigit() or not 5 <= len(qq) <= 12:
        raise MediaError("未取得可用于拉取头像的 QQ 号。")
    last_error = None
    for host in ("q1.qlogo.cn", "q2.qlogo.cn"):
        try:
            return await download_image(
                f"https://{host}/g?b=qq&nk={qq}&s={size}", session=session, timeout=timeout,
            )
        except MediaError as exc:
            last_error = exc
    raise last_error


def to_rgba_image(data: bytes, target: int = 0) -> Optional[Image.Image]:
    """将图片字节数据解码为 RGBA 格式的 PIL 图像。

    若为 GIF/WEBP 等多帧图像，取第一帧。
    若 target > 0 且图像长边超过 target，等比缩放至长边不超过 target。
    解码失败返回 None，不抛出异常。

    Args:
        data: 原始图片二进制数据。
        target: 目标长边尺寸上限，0 为不缩放。

    Returns:
        成功返回 PIL RGBA 图像，失败返回 None。
    """
    try:
        return decode_image(data, target)
    except MediaError as exc:
        logger.warning("%s", exc)
        return None


def decode_image(data: bytes, target: int = 0) -> Image.Image:
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise MediaError("图片为空或格式无效。")
    if len(data) > MAX_INPUT_BYTES:
        raise MediaLimitError("图片文件超过允许的大小。")
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.width * img.height > MAX_INPUT_PIXELS:
                raise MediaLimitError("图片像素数超过允许的上限。")
            rgba_img = img.convert("RGBA")
            if target > 0 and (rgba_img.width > target or rgba_img.height > target):
                scale = target / max(rgba_img.width, rgba_img.height)
                new_w = max(1, int(round(rgba_img.width * scale)))
                new_h = max(1, int(round(rgba_img.height * scale)))
                resample_filter = getattr(Image, "Resampling", Image).LANCZOS
                rgba_img = rgba_img.resize((new_w, new_h), resample=resample_filter)
            return rgba_img
    except Image.DecompressionBombError as exc:
        raise MediaLimitError("图片像素数超过允许的上限。") from exc
    except MediaError:
        raise
    except (OSError, SyntaxError, ValueError) as exc:
        raise MediaError("图片已损坏或格式不受支持。") from exc


class AvatarCache:
    """基于内存的线程安全 TTL + LRU 头像缓存。

    Attributes:
        max_items: 缓存容量上限，超过时淘汰最久未使用的项。
        ttl: 缓存生存周期（秒），访问时若已过期则返回 None 并删除。
    """

    def __init__(self, max_items: int = 256, ttl: int = 1800) -> None:
        """初始化头像缓存。

        Args:
            max_items: 最大条目数，达到上限时淘汰最久未使用项。
            ttl: 缓存有效时长（秒），超时项在访问时被淘汰。
        """
        self._max_items = max(1, max_items)
        self._ttl = max(1, ttl)
        self._lock = threading.Lock()
        self._cache: "OrderedDict[str, Tuple[bytes, float]]" = OrderedDict()

    def get(self, key: str) -> Optional[bytes]:
        """获取缓存中的图片字节流。

        若不存在或已过期，返回 None（过期项自动移除）。
        命中有效数据时将该项移动至最近使用位置。

        Args:
            key: 缓存键名。

        Returns:
            缓存的字节数据，未命中或过期返回 None。
        """
        with self._lock:
            if key not in self._cache:
                return None
            val, expire_at = self._cache[key]
            if time.time() > expire_at:
                del self._cache[key]
                return None
            self._cache.move_to_end(key)
            return val

    def put(self, key: str, value: bytes) -> None:
        """存入图片字节流。

        若 key 已存在，更新值与过期时间并移动至最新位置。
        若超出容量上限，淘汰最久未使用的项。

        Args:
            key: 缓存键名。
            value: 待缓存的字节数据。
        """
        with self._lock:
            expire_at = time.time() + self._ttl
            if key in self._cache:
                self._cache[key] = (value, expire_at)
                self._cache.move_to_end(key)
                return
            if len(self._cache) >= self._max_items:
                self._cache.popitem(last=False)
            self._cache[key] = (value, expire_at)

    def clear(self) -> None:
        """清空所有缓存条目。"""
        with self._lock:
            self._cache.clear()

    def __len__(self) -> int:
        """返回缓存中未过期的条目数量。"""
        with self._lock:
            now = time.time()
            expired_keys = [k for k, (_, exp) in self._cache.items() if now > exp]
            for k in expired_keys:
                del self._cache[k]
            return len(self._cache)


async def fetch_avatar_image(
    qq: Optional[str] = None,
    url: Optional[str] = None,
    size: int = 640,
    cache: Optional[AvatarCache] = None,
    target: int = 0,
    *,
    session: aiohttp.ClientSession | None = None,
    strict: bool = False,
) -> Optional[Image.Image]:
    """便捷获取头像并解码为 PIL RGBA 图像。

    先查缓存（缓存 key 规则：qq 使用 "qq:{qq}:{size}"，url 使用 "url:{url}"），
    未命中则拉取并写入缓存，最后转换为 RGBA 图像（target > 0 时按长边缩放）。
    任何一步失败返回 None，不抛出异常。

    Args:
        qq: 可选的 QQ 号码字符串。
        url: 可选的图片资源地址。
        size: 头像规格尺寸（默认 640）。
        cache: 可选的 AvatarCache 实例。
        target: 目标长边尺寸上限（默认 0，即不缩放）。

    Returns:
        成功返回 PIL RGBA 图像对象，失败返回 None。
    """
    try:
        if qq is None and url is None:
            raise MediaError("未指定头像来源。")
        cache_key = f"qq:{qq}:{size}" if qq is not None else f"url:{url}"
        data = cache.get(cache_key) if cache is not None else None
        if data is not None:
            return await run_image_worker(decode_image, data, target)
        if session is None:
            async with open_image_session() as client:
                return await fetch_avatar_image(
                    qq, url, size, cache, target, session=client, strict=True,
                )
        data = await (
            _download_qq(qq, size, session) if qq is not None
            else download_image(url, session=session)
        )
        image = await run_image_worker(decode_image, data, target)
        if cache is not None:
            cache.put(cache_key, data)
        return image
    except MediaError as exc:
        if strict:
            raise
        logger.warning("%s", exc)
        return None
