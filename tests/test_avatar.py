"""头像获取与缓存模块单元测试。

覆盖纯离线图像处理、缓存淘汰与过期、参数校验，
以及在线 QQ 头像拉取、通用图片下载与高并发缓存测试。
"""

import asyncio
import io
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from PIL import Image

from petpet.avatar import (
    AvatarCache,
    decode_image,
    fetch_avatar_by_qq,
    fetch_avatar_image,
    fetch_image_bytes,
    to_rgba_image,
)
from petpet.media import (
    MAX_INPUT_BYTES,
    MediaError,
    MediaLimitError,
    PublicResolver,
    download_image,
    read_image_reference,
    run_image_worker,
)


class TestAvatarOffline(unittest.IsolatedAsyncioTestCase):
    """纯离线单元测试用例集合。"""

    def test_input_limits_before_file_read_and_decode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            file = root / "large.png"
            with file.open("wb") as stream:
                stream.truncate(MAX_INPUT_BYTES + 1)
            with self.assertRaises(MediaLimitError):
                read_image_reference(file.as_uri(), (root,))
            with self.assertRaises(MediaError):
                read_image_reference(file.as_uri(), ())

        # Lower the pixel limit so exercising the check needs only a tiny fixture.
        buffer = io.BytesIO()
        Image.new("RGB", (8, 8)).save(buffer, format="PNG")
        with patch(f"{decode_image.__module__}.MAX_INPUT_PIXELS", 63):
            with self.assertRaises(MediaLimitError):
                decode_image(buffer.getvalue())

    async def test_download_stops_at_stream_limit(self):
        async def chunks(_):
            yield b"1234"
            yield b"5678"
            self.fail("download continued after exceeding its limit")

        session = MagicMock()
        response = session.get.return_value.__aenter__.return_value
        response.status = 200
        response.headers = {}
        response.content_length = None
        response.content.iter_chunked = chunks
        with self.assertRaises(MediaLimitError):
            await download_image("https://example.com/image.png", session=session, max_bytes=6)

    async def test_download_checks_each_redirect_and_dns_resolution(self):
        session = MagicMock()
        response = session.get.return_value.__aenter__.return_value
        response.status = 302
        response.headers = {"Location": "http://127.0.0.1/image.png"}
        with self.assertRaises(MediaError):
            await download_image("https://example.com/image.png", session=session)
        session.get.assert_called_once()

        resolve = AsyncMock(return_value=[(2, 1, 6, "", ("192.168.1.10", 443))])
        with patch.object(asyncio.get_running_loop(), "getaddrinfo", resolve):
            with self.assertRaises(MediaError):
                await PublicResolver().resolve("example.com", 443)

    async def test_download_total_timeout(self):
        session = MagicMock()

        async def slow_response():
            await asyncio.sleep(1)

        session.get.return_value.__aenter__ = AsyncMock(side_effect=slow_response)
        with self.assertRaisesRegex(MediaError, "超时"):
            await download_image("https://example.com/image.png", session=session, timeout=0.01)

    async def test_cancelled_worker_keeps_slot_until_thread_exits(self):
        slot = asyncio.Semaphore(1)
        ready = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()

        def work():
            loop.call_soon_threadsafe(ready.set)
            release.wait(2)

        async def use_slot():
            async with slot:
                await run_image_worker(work)

        task = asyncio.create_task(use_slot())
        try:
            await asyncio.wait_for(ready.wait(), timeout=2)
            task.cancel()
            await asyncio.sleep(0)
            self.assertTrue(slot.locked())
        finally:
            release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(slot.locked())

    def test_to_rgba_image_png(self) -> None:
        """测试对合法的自造 PNG 字节解码为 RGBA 图像且尺寸一致。"""
        raw_img = Image.new("RGBA", (80, 50), color=(255, 0, 0, 255))
        buf = io.BytesIO()
        raw_img.save(buf, format="PNG")
        data = buf.getvalue()

        result = to_rgba_image(data)
        self.assertIsNotNone(result)
        self.assertEqual(result.mode, "RGBA")
        self.assertEqual(result.size, (80, 50))
        self.assertEqual(result.getpixel((0, 0)), (255, 0, 0, 255))

    def test_to_rgba_image_corrupt(self) -> None:
        """测试对垃圾字节或空字节返回 None。"""
        self.assertIsNone(to_rgba_image(b"not_an_image_binary_content"))
        self.assertIsNone(to_rgba_image(b""))

    def test_to_rgba_image_multiframe_gif(self) -> None:
        """测试对自造的多帧 GIF 动图只返回第一帧。"""
        frame1 = Image.new("RGB", (60, 60), color=(255, 0, 0))  # 红色
        frame2 = Image.new("RGB", (60, 60), color=(0, 255, 0))  # 绿色
        buf = io.BytesIO()
        frame1.save(buf, format="GIF", save_all=True, append_images=[frame2])
        data = buf.getvalue()

        result = to_rgba_image(data)
        self.assertIsNotNone(result)
        self.assertEqual(result.mode, "RGBA")
        self.assertEqual(result.size, (60, 60))
        self.assertEqual(result.getpixel((0, 0))[:3], (255, 0, 0))

    def test_to_rgba_image_target_scaling(self) -> None:
        """测试 target=64 时返回图像的长边不超过 64。"""
        large_img = Image.new("RGBA", (128, 64), color=(0, 0, 255, 255))
        buf = io.BytesIO()
        large_img.save(buf, format="PNG")
        data = buf.getvalue()

        scaled = to_rgba_image(data, target=64)
        self.assertIsNotNone(scaled)
        self.assertLessEqual(max(scaled.size), 64)
        self.assertEqual(scaled.size, (64, 32))
        self.assertEqual(scaled.mode, "RGBA")

    def test_avatar_cache_lifecycle(self) -> None:
        """测试 AvatarCache 的 put/get/ttl 过期/LRU 淘汰/clear/__len__。"""
        # 1. 基础 put/get 与 __len__
        cache = AvatarCache(max_items=2, ttl=10)
        self.assertEqual(len(cache), 0)
        cache.put("k1", b"val1")
        self.assertEqual(len(cache), 1)
        self.assertEqual(cache.get("k1"), b"val1")
        self.assertIsNone(cache.get("k_missing"))

        # 2. LRU 淘汰测试
        cache.put("k2", b"val2")
        self.assertEqual(len(cache), 2)
        # 访问 k1，使 k2 变为最久未使用
        _ = cache.get("k1")
        cache.put("k3", b"val3")
        self.assertEqual(len(cache), 2)
        self.assertEqual(cache.get("k1"), b"val1")
        self.assertIsNone(cache.get("k2"))
        self.assertEqual(cache.get("k3"), b"val3")

        # 3. clear 测试
        cache.clear()
        self.assertEqual(len(cache), 0)
        self.assertIsNone(cache.get("k1"))
        self.assertIsNone(cache.get("k3"))

        # 4. TTL 过期测试（ttl=1，休眠 1.2 秒后验证）
        ttl_cache = AvatarCache(max_items=5, ttl=1)
        ttl_cache.put("temp", b"expire_val")
        self.assertEqual(len(ttl_cache), 1)
        self.assertEqual(ttl_cache.get("temp"), b"expire_val")
        time.sleep(1.2)
        self.assertIsNone(ttl_cache.get("temp"))
        self.assertEqual(len(ttl_cache), 0)

    async def test_fetch_avatar_by_qq_invalid(self) -> None:
        """测试非法 QQ 号立即返回 None，不发起实际网络请求。"""
        self.assertIsNone(await fetch_avatar_by_qq("abc"))
        self.assertIsNone(await fetch_avatar_by_qq("123"))
        self.assertIsNone(await fetch_avatar_by_qq("1234567890123"))

    async def test_fetch_image_bytes_invalid_scheme(self) -> None:
        """测试不支持的网络协议立即返回 None。"""
        self.assertIsNone(await fetch_image_bytes("ftp://example.com/image.png"))
        self.assertIsNone(await fetch_image_bytes("file:///etc/hosts"))

    async def test_fetch_avatar_image_cache_hit(self) -> None:
        """测试 fetch_avatar_image 命中缓存时的返回行为。"""
        cache = AvatarCache(max_items=10, ttl=300)
        img_mock = Image.new("RGBA", (50, 50), color=(12, 34, 56, 255))
        buf = io.BytesIO()
        img_mock.save(buf, format="PNG")
        cache.put("qq:123456:640", buf.getvalue())

        result = await fetch_avatar_image(qq="123456", size=640, cache=cache, target=32)
        self.assertIsNotNone(result)
        self.assertEqual(result.size, (32, 32))
        self.assertEqual(result.getpixel((0, 0)), (12, 34, 56, 255))


class TestAvatarOnline(unittest.IsolatedAsyncioTestCase):
    """联网与并发单元测试用例集合。"""

    async def test_fetch_avatar_by_qq_online(self) -> None:
        """测试真实拉取 QQ 号为 10001 的头像字节并成功解码为 RGBA 图像。"""
        try:
            data = await fetch_avatar_by_qq("10001", size=640, timeout=10.0)
        except Exception as e:
            self.skipTest(f"[跳过] 网络请求发生异常: {e}")

        if data is None:
            self.skipTest("[跳过] QQ 头像源当前不可达或未返回数据")

        self.assertGreater(len(data), 100)
        img = to_rgba_image(data)
        self.assertIsNotNone(img)
        self.assertEqual(img.mode, "RGBA")
        self.assertGreater(img.width, 0)
        self.assertGreater(img.height, 0)

    async def test_fetch_image_bytes_online(self) -> None:
        """测试真实下载头像 URL 并返回有效字节。"""
        url = "https://q1.qlogo.cn/g?b=qq&nk=10001&s=100"
        try:
            data = await fetch_image_bytes(url, timeout=10.0)
        except Exception as e:
            self.skipTest(f"[跳过] 网络请求发生异常: {e}")

        if data is None:
            self.skipTest("[跳过] 图片链接当前不可达")

        self.assertGreater(len(data), 0)

    async def test_concurrent_fetch_avatar_image(self) -> None:
        """测试 20 次并发获取同一 QQ 头像并断言缓存行为。"""
        cache = AvatarCache(max_items=10, ttl=300)
        try:
            tasks = [
                fetch_avatar_image(qq="10001", size=100, cache=cache, target=64)
                for _ in range(20)
            ]
            results = await asyncio.gather(*tasks)
        except Exception as e:
            self.skipTest(f"[跳过] 并发网络拉取异常: {e}")

        all_images = all(isinstance(r, Image.Image) for r in results)
        all_none = all(r is None for r in results)
        self.assertTrue(all_images or all_none, "并发结果必须全为图像对象或全为 None")

        if all_images:
            for r in results:
                self.assertLessEqual(max(r.size), 64)

        self.assertLessEqual(len(cache), 5)


if __name__ == "__main__":
    unittest.main()
