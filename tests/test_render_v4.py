"""旧格式模板渲染引擎单元测试模块。

测试覆盖真实渲染产物、魔数格式、像素差异、DEFORM 透视变形、
round 椭圆遮罩边界、错误容错边界以及核心模板渲染性能。
"""

import io
import os
import time
import unittest
from typing import Dict

import numpy as np
from PIL import Image

from petpet.render_v4 import render_v4
from petpet.template_v4 import load_template_v4
from petpet.types import RenderResult


class TestRenderV4(unittest.TestCase):
    """旧格式模板解析与渲染单元测试集。"""

    @classmethod
    def setUpClass(cls) -> None:
        """初始化测试所需的根目录路径与测试头像。"""
        # 项目根目录
        cls.root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cls.data_dir = os.path.join(cls.root_dir, "data", "xmmt.dituon.petpet")

        # 构造一张 200x200 纯红色测试头像
        cls.red_avatar = Image.new("RGBA", (200, 200), (255, 0, 0, 255))
        cls.images: Dict[str, Image.Image] = {
            "to": cls.red_avatar,
            "from": cls.red_avatar,
        }

    def _get_template_path(self, name: str) -> str:
        """获取指定名称模板的绝对路径。"""
        return os.path.join(self.data_dir, name)

    def test_render_typical_templates(self) -> None:
        """测试 1: 渲染典型模板（petpet/hammer/rub/hold_sign/kiss/pat/anyasuki）产物有效性。"""
        template_names = [
            "petpet",
            "hammer",
            "rub",
            "hold_sign",
            "kiss",
            "pat",
            "anyasuki",
        ]
        for name in template_names:
            tpl_path = self._get_template_path(name)
            tpl = load_template_v4(tpl_path)
            res = render_v4(tpl, self.images)

            self.assertIsNotNone(res, f"模板 {name} 渲染结果不应为 None")
            self.assertIsInstance(res, RenderResult, f"模板 {name} 应返回 RenderResult 实例")
            self.assertGreater(len(res.data), 0, f"模板 {name} 输出数据不能为空")
            self.assertIn(res.ext, ("gif", "png"), f"模板 {name} 扩展名应为 gif 或 png")
            self.assertGreater(res.width, 0, f"模板 {name} 宽度应大于 0")
            self.assertGreater(res.height, 0, f"模板 {name} 高度应大于 0")
            self.assertGreater(res.frames, 0, f"模板 {name} 帧数应大于 0")

            expected_ext = "png" if (tpl.type == "IMG" or tpl.frame_count == 0) else "gif"
            self.assertEqual(res.ext, expected_ext, f"模板 {name} 扩展名不匹配")

    def test_output_format_magic_bytes(self) -> None:
        """测试 2: 断言 GIF 模板输出以 b'GIF8' 开头，PNG 模板以 b'\\x89PNG' 开头。"""
        # 测试 GIF 模板
        gif_tpl = load_template_v4(self._get_template_path("petpet"))
        gif_res = render_v4(gif_tpl, self.images)
        self.assertEqual(gif_res.ext, "gif")
        self.assertTrue(gif_res.data.startswith(b"GIF8"), "GIF 模板输出数据未以 b'GIF8' 开头")

        # 测试 PNG 模板
        png_tpl = load_template_v4(self._get_template_path("anyasuki"))
        png_res = render_v4(png_tpl, self.images)
        self.assertEqual(png_res.ext, "png")
        self.assertTrue(png_res.data.startswith(b"\x89PNG"), "PNG 模板输出数据未以 b'\\x89PNG' 开头")

    def test_avatar_pixels_rendered(self) -> None:
        """测试 3: 断言渲染结果第 0 帧中头像像素确实被绘制，与背景帧差异像素数 > 100。"""
        tpl = load_template_v4(self._get_template_path("petpet"))
        res = render_v4(tpl, self.images)

        # 解码渲染输出的第 0 帧
        with Image.open(io.BytesIO(res.data)) as gif_im:
            gif_im.seek(0)
            rendered_frame0 = gif_im.convert("RGBA")

        # 对比背景帧第 0 帧
        bg_frame0 = tpl.frames[0].convert("RGBA")
        self.assertEqual(rendered_frame0.size, bg_frame0.size)

        arr_rendered = np.array(rendered_frame0)
        arr_bg = np.array(bg_frame0)

        # 统计在 RGB 或 A 上存在差异的像素数量
        diff_count = int(np.sum(np.any(arr_rendered != arr_bg, axis=-1)))
        self.assertGreater(
            diff_count,
            100,
            f"渲染帧与原背景帧不同像素数应大于 100，实际仅为 {diff_count}",
        )

    def test_deform_template_hold_sign(self) -> None:
        """测试 4: 断言 DEFORM 模板（hold_sign）能正常渲染且输出尺寸等于背景帧尺寸。"""
        tpl = load_template_v4(self._get_template_path("hold_sign"))
        res = render_v4(tpl, self.images)

        self.assertEqual(res.ext, "gif")
        self.assertEqual(res.width, tpl.canvas_width)
        self.assertEqual(res.height, tpl.canvas_height)
        self.assertEqual(res.frames, tpl.frame_count)

        with Image.open(io.BytesIO(res.data)) as gif_im:
            gif_im.seek(0)
            self.assertEqual(gif_im.size, (tpl.canvas_width, tpl.canvas_height))

    def test_round_ellipse_mask_effect(self) -> None:
        """测试 5: 断言 round=true 模板（hammer）在头像外侧角点像素与背景一致（椭圆生效）。"""
        tpl = load_template_v4(self._get_template_path("hammer"))
        res = render_v4(tpl, self.images)

        with Image.open(io.BytesIO(res.data)) as gif_im:
            gif_im.seek(0)
            rendered_f0 = gif_im.convert("RGBA")

        bg_f0 = tpl.frames[0].convert("RGBA")

        # hammer 第 0 帧头像矩形 pos = [62, 143, 158, 113]
        x, y, w, h = 62, 143, 158, 113

        # 椭圆内切于矩形，四个角顶点外侧应当未被头像覆盖，保持背景像素
        corner_points = [
            (x + 2, y + 2),
            (x + w - 3, y + 2),
            (x + 2, y + h - 3),
            (x + w - 3, y + h - 3),
        ]
        for pt in corner_points:
            rendered_pixel = rendered_f0.getpixel(pt)
            bg_pixel = bg_f0.getpixel(pt)
            self.assertEqual(
                rendered_pixel,
                bg_pixel,
                f"角点 {pt} 像素应与背景一致，实际 rendered={rendered_pixel}, bg={bg_pixel}",
            )

        # 中心点应当被红色头像覆盖
        center_pt = (x + w // 2, y + h // 2)
        center_pixel = rendered_f0.getpixel(center_pt)
        # 红色通道显著且非全透明
        self.assertGreaterEqual(center_pixel[0], 200, "头像中心点红色通道应生效")
        self.assertGreaterEqual(center_pixel[3], 200, "头像中心点应为不透明")

    def test_missing_avatar_boundary(self) -> None:
        """测试 6.1: 头像缺失时渲染不抛出异常，优雅跳过缺失的头像绘制。"""
        tpl = load_template_v4(self._get_template_path("petpet"))

        # 传入完全空的头像字典
        res_empty = render_v4(tpl, {})
        self.assertIsNotNone(res_empty)
        self.assertGreater(len(res_empty.data), 0)

        # 传入键对应 None 的头像字典
        res_none = render_v4(tpl, {"to": None, "from": None})  # type: ignore
        self.assertIsNotNone(res_none)
        self.assertGreater(len(res_none.data), 0)

    def test_not_found_template_boundary(self) -> None:
        """测试 6.2: 模板目录不存在时 load_template_v4 抛 FileNotFoundError。"""
        non_existent_dir = os.path.join(self.data_dir, "non_existent_template_xyz_12345")
        with self.assertRaises(FileNotFoundError):
            load_template_v4(non_existent_dir)

    def test_render_performance_petpet(self) -> None:
        """测试 7: 性能测试，连续渲染 petpet 模板 20 次总耗时小于 10 秒。"""
        tpl = load_template_v4(self._get_template_path("petpet"))

        start_time = time.perf_counter()
        iteration_count = 20
        for _ in range(iteration_count):
            res = render_v4(tpl, self.images)
            self.assertGreater(len(res.data), 0)

        total_elapsed = time.perf_counter() - start_time
        avg_time = (total_elapsed / iteration_count) * 1000.0

        self.assertLess(
            total_elapsed,
            10.0,
            f"渲染 petpet 20 次总耗时 {total_elapsed:.2f}s 超过了 10 秒阈值",
        )


if __name__ == "__main__":
    unittest.main()
