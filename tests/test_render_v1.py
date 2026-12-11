from __future__ import annotations

import io
import os
import unittest
from typing import Dict

import numpy as np
from PIL import Image, ImageChops, ImageSequence

from petpet.render_v1 import render_v1
from petpet.template_v1 import load_template_v1
from petpet.types import RenderResult


class TestRenderV1(unittest.TestCase):
    """新格式模板解析与渲染引擎单元测试套件。"""

    @classmethod
    def setUpClass(cls) -> None:
        """初始化测试基准数据与测试环境路径。"""
        # 项目根目录与素材目录
        cls.project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        cls.data_dir = os.path.join(cls.project_root, "data", "xmmt.dituon.petpet")
        cls.out_dir = os.path.join(cls.project_root, "tests", "out_v1")
        os.makedirs(cls.out_dir, exist_ok=True)

        cls.template_names = [
            "some",
            "pledge",
            "ganma",
            "dlss5",
            "mirage",
            "pyramid",
            "flick",
            "hello",
            "flush",
            "hypnosis_app",
        ]

        # 自造 200x200 头像：to 为纯蓝色，from 为纯绿色
        cls.to_avatar = Image.new("RGBA", (200, 200), (0, 0, 255, 255))
        cls.from_avatar = Image.new("RGBA", (200, 200), (0, 255, 0, 255))
        cls.images: Dict[str, Image.Image] = {
            "to": cls.to_avatar,
            "from": cls.from_avatar,
        }

    def test_01_load_all_templates(self) -> None:
        """测试 load_template_v1 能成功解析全部 10 个新格式模板。"""
        for name in self.template_names:
            tmpl_dir = os.path.join(self.data_dir, name)
            tmpl = load_template_v1(tmpl_dir)
            self.assertEqual(tmpl.name, name, f"[失败] 模板名称不匹配: {tmpl.name} != {name}")
            self.assertIn(tmpl.type, ("gif", "image"), f"[失败] 非法模板类型: {tmpl.type}")
            # 断言 elements 数量 > 0（或纯背景动画 frames 非空）
            self.assertTrue(
                len(tmpl.elements) > 0 or len(tmpl.frames) > 0,
                f"[失败] 模板 {name} 的 elements 与 frames 均为空",
            )

    def test_dual_format_background_and_caption(self):
        for name in ("certificate", "sad_news"):
            with self.subTest(template=name):
                directory = os.path.join(self.data_dir, name)
                template = load_template_v1(directory)
                background_source = next(
                    element.raw["src"]
                    for element in template.elements
                    if element.type == "background"
                )
                default = render_v1(template, {})
                custom = render_v1(template, {}, {"raw": "Caption"})
                with (
                    Image.open(io.BytesIO(default.data)) as initial,
                    Image.open(io.BytesIO(custom.data)) as edited,
                    Image.open(os.path.join(directory, background_source)) as background,
                ):
                    self.assertEqual(initial.size, background.size)
                    self.assertEqual(edited.convert("RGB").getpixel((0, 0)), background.convert("RGB").getpixel((0, 0)))
                    changed = ImageChops.difference(initial.convert("RGB"), edited.convert("RGB")).getbbox()
                    self.assertIsNotNone(changed)

    def test_dual_format_animated_overlay_has_expected_timeline(self):
        for name, size, count, delay in (("control", (480, 300), 17, 70), ("cum", (200, 125), 13, 100)):
            with self.subTest(template=name):
                template = load_template_v1(os.path.join(self.data_dir, name))
                image = Image.new("RGBA", (160, 100), (244, 28, 28, 255))
                result = render_v1(template, {"to": image})
                self.assertEqual((result.width, result.height, result.frames), (*size, count))
                with Image.open(io.BytesIO(result.data)) as animation:
                    self.assertEqual(animation.format, "GIF")
                    self.assertEqual(animation.n_frames, count)
                    self.assertEqual(sum(frame.info["duration"] for frame in ImageSequence.Iterator(animation)), count * delay)

    def test_02_render_all_templates_and_save(self) -> None:
        """测试 10 个模板全部真实渲染，断言尺寸与数据非空，并将产物保存至 tests/out_v1/。"""
        for name in self.template_names:
            tmpl_dir = os.path.join(self.data_dir, name)
            tmpl = load_template_v1(tmpl_dir)
            result = render_v1(tmpl, self.images)

            self.assertIsInstance(result, RenderResult)
            self.assertGreater(len(result.data), 0, f"[失败] 模板 {name} 渲染输出字节为空")
            self.assertGreater(result.width, 0, f"[失败] 模板 {name} 输出宽度非法: {result.width}")
            self.assertGreater(result.height, 0, f"[失败] 模板 {name} 输出高度非法: {result.height}")
            self.assertGreater(result.frames, 0, f"[失败] 模板 {name} 输出帧数非法: {result.frames}")

            # 保存渲染产物到 out_v1 目录供核查
            out_file = os.path.join(self.out_dir, f"{name}.{result.ext}")
            with open(out_file, "wb") as f:
                f.write(result.data)
            self.assertTrue(os.path.isfile(out_file), f"[失败] 无法写入输出文件: {out_file}")

    def test_03_output_magic_header(self) -> None:
        """测试输出格式正确：gif 模板以 b'GIF8' 开头，image 模板以 b'\\x89PNG' 开头。"""
        for name in self.template_names:
            tmpl_dir = os.path.join(self.data_dir, name)
            tmpl = load_template_v1(tmpl_dir)
            result = render_v1(tmpl, self.images)

            if tmpl.type == "gif":
                self.assertEqual(result.ext, "gif")
                self.assertTrue(
                    result.data.startswith(b"GIF8"),
                    f"[失败] GIF 模板 {name} 输出头不是 GIF8: {result.data[:4]}",
                )
            else:
                self.assertEqual(result.ext, "png")
                self.assertTrue(
                    result.data.startswith(b"\x89PNG"),
                    f"[失败] IMG 模板 {name} 输出头不是 PNG: {result.data[:4]}",
                )

    def test_04_mirage_filter(self) -> None:
        """测试 mirage 模板的输出尺寸等于 to 头像尺寸，且像素在白底和黑底查看下分别接近 to 与 from。"""
        tmpl_dir = os.path.join(self.data_dir, "mirage")
        tmpl = load_template_v1(tmpl_dir)
        result = render_v1(tmpl, self.images)

        # 1. 断言输出尺寸等于 to 头像尺寸 (200x200)
        self.assertEqual(result.width, self.to_avatar.width)
        self.assertEqual(result.height, self.to_avatar.height)

        # 2. 图像解析与查看合成
        img = Image.open(io.BytesIO(result.data)).convert("RGBA")
        self.assertEqual(img.size, (self.to_avatar.width, self.to_avatar.height))

        # 白色背景查看
        white_bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
        view_white = Image.alpha_composite(white_bg, img).convert("RGB")
        arr_white = np.array(view_white)

        # 黑色背景查看
        black_bg = Image.new("RGBA", img.size, (0, 0, 0, 255))
        view_black = Image.alpha_composite(black_bg, img).convert("RGB")
        arr_black = np.array(view_black)

        # 原图数组
        raw_arr = np.array(img)

        # 像素统计断言：
        # 在白色背景查看下，B 通道大于 G 通道且显著大于 R 通道（偏蓝，接近 to 纯蓝头像）
        blue_dominant_pixels = np.sum((arr_white[..., 2] >= arr_white[..., 1]) & (arr_white[..., 2] > arr_white[..., 0] + 20))
        self.assertGreater(
            blue_dominant_pixels,
            100,
            f"[失败] 白底查看下未找到显著偏蓝像素: {blue_dominant_pixels}",
        )

        # 在黑色背景查看下，G 通道保留显著数值且显著大于 R 通道（保留 from 纯绿特征）
        green_active_pixels = np.sum((arr_black[..., 1] > arr_black[..., 0] + 20) & (arr_black[..., 1] >= 40))
        self.assertGreater(
            green_active_pixels,
            100,
            f"[失败] 黑底查看下未找到显著偏绿像素: {green_active_pixels}",
        )

        # 输出图中存在明显偏绿（G通道高）和偏蓝（B通道高）的像素特征
        raw_green_pixels = np.sum(raw_arr[..., 1] > raw_arr[..., 0] + 30)
        raw_blue_pixels = np.sum(raw_arr[..., 2] > raw_arr[..., 0] + 30)
        self.assertGreater(raw_green_pixels, 100, "[失败] 输出图中缺少明显偏绿像素")
        self.assertGreater(raw_blue_pixels, 100, "[失败] 输出图中缺少明显偏蓝像素")

    def test_05_boundary_conditions(self) -> None:
        """测试边界情况：模板目录不存在抛 FileNotFoundError；缺少 to 头像时渲染不抛异常。"""
        # 模板目录不存在
        with self.assertRaises(FileNotFoundError):
            load_template_v1(os.path.join(self.data_dir, "non_existent_template_xyz"))

        # 缺少 to 头像
        empty_images: Dict[str, Image.Image] = {"from": self.from_avatar}
        for name in self.template_names:
            tmpl_dir = os.path.join(self.data_dir, name)
            tmpl = load_template_v1(tmpl_dir)
            try:
                res = render_v1(tmpl, empty_images)
                self.assertIsInstance(res, RenderResult)
                self.assertGreater(len(res.data), 0)
            except Exception as e:
                self.fail(f"[失败] 缺少 to 头像时模板 {name} 抛出异常: {e}")


if __name__ == "__main__":
    unittest.main()
