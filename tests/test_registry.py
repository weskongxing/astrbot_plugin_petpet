"""模板注册表与字体模块单元测试。

验证 Registry 加载真实素材目录、别名与模糊查找、随机选取、
字体解析与渲染、边界条件等核心契约。
"""

import os
import unittest
from PIL import Image, ImageDraw

from petpet.fonts import FONT_DIR, load_font, resolve_font
from petpet.registry import Registry, TemplateInfo

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA_DIR = os.path.join(PROJECT_ROOT, "data", "xmmt.dituon.petpet")


class TestRegistry(unittest.TestCase):
    """Registry 与字体模块测试用例集。"""

    @classmethod
    def setUpClass(cls) -> None:
        """加载真实素材目录构建测试用注册表。"""
        cls.registry = Registry(data_dir=DATA_DIR)
        cls.total_count = cls.registry.load()

    def test_01_registry_load_counts(self) -> None:
        """测试 1: Registry 加载真实素材目录，断言总数与 v4/v1 数量分配。"""
        templates = self.registry.all()
        self.assertEqual(len(templates), 148)
        self.assertEqual(self.total_count, 148)

        v4_count = sum(1 for t in templates if t.format == "v4")
        v1_count = sum(1 for t in templates if t.format == "v1")
        self.assertEqual(v4_count, 138)
        self.assertEqual(v1_count, 10)
        self.assertEqual(v4_count + v1_count, self.total_count)

    def test_02_registry_find(self) -> None:
        """测试 2: 精确查找、大小写忽略、模糊查找与不存在模板。"""
        # find("摸头") 命中 petpet
        res_petpet = self.registry.find("摸头")
        self.assertIsNotNone(res_petpet)
        self.assertEqual(res_petpet.name, "petpet")

        # find("锤") 命中 hammer
        res_hammer = self.registry.find("锤")
        self.assertIsNotNone(res_hammer)
        self.assertEqual(res_hammer.name, "hammer")

        # find("PETPET") 命中 petpet（大小写忽略）
        res_upper = self.registry.find("PETPET")
        self.assertIsNotNone(res_upper)
        self.assertEqual(res_upper.name, "petpet")

        # find("不存在的模板名xyz") 返回 None
        res_none = self.registry.find("不存在的模板名xyz")
        self.assertIsNone(res_none)

    def test_03_template_validity(self) -> None:
        """测试 3: 全部模板 name 唯一、path 存在且是目录、format 取值合法。"""
        templates = self.registry.all()
        names = [t.name for t in templates]
        self.assertEqual(len(names), len(set(names)), "存在重复的模板名称")

        for t in templates:
            self.assertTrue(os.path.isdir(t.path), f"模板路径非有效目录: {t.path}")
            self.assertIn(t.format, {"v4", "v1"}, f"模板格式非法: {t.format}")
            self.assertGreater(t.frame_count, 0, f"模板帧数必须大于 0: {t.name}")
            self.assertTrue(len(t.aliases) > 0, f"模板别名列表不能为空: {t.name}")
            self.assertTrue(len(t.display) > 0, f"模板 display 不能为空: {t.name}")

    def test_04_registry_random(self) -> None:
        """测试 4: random() 返回的模板 hidden 必须为 False。"""
        for _ in range(30):
            t = self.registry.random()
            self.assertIsNotNone(t)
            self.assertFalse(t.hidden, f"随机选取的模板 hidden 必须为 False: {t.name}")
            self.assertTrue(t.in_random_list, f"随机选取的模板 in_random_list 必须为 True: {t.name}")

    def test_05_resolve_font(self) -> None:
        """测试 5: resolve_font 解析规则断言。"""
        # resolve_font("MiSans") 以 MiSans-Bold.ttf 结尾
        font_misans = resolve_font("MiSans")
        self.assertIsNotNone(font_misans)
        self.assertTrue(font_misans.endswith("MiSans-Bold.ttf"), f"路径未以 MiSans-Bold.ttf 结尾: {font_misans}")

        # resolve_font("Aller") 以 Aller-Bold.ttf 结尾
        font_aller = resolve_font("Aller")
        self.assertIsNotNone(font_aller)
        self.assertTrue(font_aller.endswith("Aller-Bold.ttf"), f"路径未以 Aller-Bold.ttf 结尾: {font_aller}")

        # resolve_font(None) 为 None
        self.assertIsNone(resolve_font(None))
        self.assertIsNone(resolve_font(""))

    def test_06_load_font_draw(self) -> None:
        """测试 6: load_font(40, "MiSans") 能被 ImageDraw.text 真实画字。"""
        font = load_font(40, "MiSans")
        self.assertIsNotNone(font)

        img = Image.new("RGBA", (200, 100), (255, 255, 255, 0))
        draw = ImageDraw.Draw(img)
        draw.text((10, 10), "测试文本", font=font, fill=(0, 0, 0, 255))

        bbox = img.getbbox()
        self.assertIsNotNone(bbox, "绘制文字后图像内容不应为空")
        w = bbox[2] - bbox[0]
        h = bbox[3] - bbox[1]
        self.assertGreater(w, 0)
        self.assertGreater(h, 0)

    def test_07_nonexistent_dir_boundary(self) -> None:
        """测试 7: Registry 指向不存在目录时 load() 返回 0 且不抛异常。"""
        non_existent = os.path.join(PROJECT_ROOT, "non_existent_dir_path_test_123")
        reg = Registry(data_dir=non_existent)
        count = reg.load()
        self.assertEqual(count, 0)
        self.assertEqual(len(reg.all()), 0)
        self.assertEqual(len(reg.names()), 0)
        self.assertIsNone(reg.find("petpet"))
        self.assertIsNone(reg.random())


if __name__ == "__main__":
    unittest.main()
