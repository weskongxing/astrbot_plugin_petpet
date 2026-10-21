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
import urllib.parse

import httpx
from PIL import Image

__all__ = [
    "fetch_avatar_by_qq",
    "fetch_image_bytes",
    "to_rgba_image",
    "AvatarCache",
    "fetch_avatar_image",
]

logger = logging.getLogger("petpet.avatar")

DEFAULT_USER_AGENT: str = "Mozilla/5.0 (compatible; AstrBotPetpet/1.0)"
DEFAULT_MAX_BYTES: int = 8 * 1024 * 1024  # 8MB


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
    if not isinstance(url, str):
        logger.warning(f"[警告] URL 必须为字符串类型: {type(url)}")
        return None

    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme.lower() not in ("http", "https"):
        logger.warning(f"[警告] 不支持的网络协议: {parsed.scheme} ({url})")
        return None

    headers = {"User-Agent": DEFAULT_USER_AGENT}
    client_timeout = httpx.Timeout(timeout, connect=timeout, read=timeout, write=timeout)

    try:
        async with httpx.AsyncClient(timeout=client_timeout, follow_redirects=True) as client:
            async with client.stream("GET", url, headers=headers) as resp:
                if resp.status_code != 200:
                    logger.warning(f"[警告] 下载图片返回非 200 状态码: {resp.status_code} ({url})")
                    return None

                content_length = resp.headers.get("content-length")
                if content_length is not None and content_length.isdigit():
                    if int(content_length) > max_bytes:
                        logger.warning(
                            f"[警告] 响应体积预检超过上限: {content_length} > {max_bytes} ({url})"
                        )
                        return None

                chunks = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        logger.warning(
                            f"[警告] 流式下载体积超过上限: {total} > {max_bytes} ({url})"
                        )
                        return None
                    chunks.append(chunk)

                return b"".join(chunks)
    except Exception as e:
        logger.warning(f"[警告] 下载图片发生网络或连接异常: {e} ({url})")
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
    if not isinstance(qq, str) or not qq.isdigit() or not (5 <= len(qq) <= 12):
        logger.warning(f"[警告] 非法的 QQ 号码: {qq}")
        return None

    urls = [
        f"https://q1.qlogo.cn/g?b=qq&nk={qq}&s={size}",
        f"https://q2.qlogo.cn/g?b=qq&nk={qq}&s={size}",
    ]

    for url in urls:
        data = await fetch_image_bytes(url, timeout=timeout)
        if data is not None and len(data) > 100:
            return data

    logger.warning(f"[警告] 获取 QQ {qq} 头像失败（所有源均不可用）")
    return None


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
    if not data or not isinstance(data, (bytes, bytearray)):
        logger.warning("[警告] 无效的图片字节数据")
        return None

    try:
        with Image.open(io.BytesIO(data)) as img:
            img.seek(0)
            rgba_img = img.convert("RGBA")
            if target > 0 and (rgba_img.width > target or rgba_img.height > target):
                scale = target / max(rgba_img.width, rgba_img.height)
                new_w = max(1, int(round(rgba_img.width * scale)))
                new_h = max(1, int(round(rgba_img.height * scale)))
                resample_filter = getattr(Image, "Resampling", Image).LANCZOS
                rgba_img = rgba_img.resize((new_w, new_h), resample=resample_filter)
            return rgba_img
    except Exception as e:
        logger.warning(f"[警告] 图像解码失败: {e}")
        return None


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
    if qq is not None:
        cache_key = f"qq:{qq}:{size}"
        is_qq = True
    elif url is not None:
        cache_key = f"url:{url}"
        is_qq = False
    else:
        logger.warning("[警告] 未提供 qq 或 url 参数")
        return None

    data: Optional[bytes] = None
    if cache is not None:
        data = cache.get(cache_key)

    if data is None:
        if is_qq:
            data = await fetch_avatar_by_qq(str(qq), size=size)
        else:
            data = await fetch_image_bytes(str(url))

        if data is None:
            return None

        if cache is not None:
            cache.put(cache_key, data)

    return to_rgba_image(data, target=target)
