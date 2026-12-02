"""指令解析模块 tests.test_dispatch 的单元测试。"""

import os
import unittest

from petpet.text import resolve_text

from petpet.dispatch import (
    HELP_KEYWORDS,
    LIST_KEYWORDS,
    RANDOM_KEYWORDS,
    build_alias_pattern,
    build_keyword_pattern,
    strip_at_text,
    extract_qq,
    parse_command,
    split_first_token,
    strip_prefix,
)
from petpet.registry import Registry

DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "xmmt.dituon.petpet",
)


class TestDispatchHelpers(unittest.TestCase):
    """测试文本处理辅助函数。"""

    def test_strip_prefix(self):
        """测试唤醒前缀剥离。"""
        self.assertEqual(strip_prefix("/摸头 @张三"), ("摸头 @张三", True))
        self.assertEqual(strip_prefix("#摸头"), ("摸头", True))
        self.assertEqual(strip_prefix("摸头"), ("摸头", False))
        self.assertEqual(strip_prefix(""), ("", False))
        self.assertEqual(strip_prefix("  /  摸头 "), ("摸头", True))

    def test_split_first_token(self):
        """测试词元切分。"""
        self.assertEqual(split_first_token("摸头 @张三"), ("摸头", "@张三"))
        self.assertEqual(split_first_token("摸头"), ("摸头", ""))
        self.assertEqual(split_first_token("   "), ("", ""))
        self.assertEqual(split_first_token("petpet 亲 12345"), ("petpet", "亲 12345"))

    def test_strip_at_text(self):
        """测试清理适配器渲染出的 At 文本。"""
        self.assertEqual(
            strip_at_text("petpet列表 摸 @用户10002(10002)"), "petpet列表 摸"
        )
        self.assertEqual(strip_at_text("摸头 @张三(12345678)"), "摸头")
        # 用户手写的 @12345678 不应被清理
        self.assertEqual(strip_at_text("摸头 @12345678"), "摸头 @12345678")
        self.assertEqual(strip_at_text(""), "")

    def test_extract_qq(self):
        """测试 QQ 号提取。"""
        self.assertEqual(extract_qq("@张三 12345678"), "12345678")
        self.assertEqual(extract_qq("1234567890123"), None)
        self.assertEqual(extract_qq("123"), None)
        self.assertEqual(extract_qq("没有数字"), None)
        self.assertEqual(extract_qq("abc12345def"), "12345")

    def test_build_alias_pattern(self):
        """测试派发正则构建与匹配行为。"""
        import re

        pattern = build_alias_pattern(
            ["摸头", "petpet", "锤"],
            prefixes="/#",
            command_names=("petpet",),
        )
        compiled = re.compile(pattern)
        self.assertTrue(compiled.search("/摸头 @张三"))
        self.assertTrue(compiled.search("摸头"))
        self.assertTrue(compiled.search("锤 12345"))
        self.assertTrue(compiled.search("/锤"))
        # 排除的指令名不应出现在正则中
        self.assertFalse(compiled.search("/petpet 摸头"))
        # 边界要求：别名后必须跟空白、结尾或标点
        self.assertFalse(compiled.search("摸头杀"))
        self.assertFalse(compiled.search("锤子掉了"))

    def test_build_keyword_pattern(self):
        """测试无空格关键字写法的派发正则。"""
        import re

        pattern = build_keyword_pattern(
            command_names=("petpet", "pp"),
            keywords=HELP_KEYWORDS + LIST_KEYWORDS + RANDOM_KEYWORDS,
        )
        compiled = re.compile(pattern)
        self.assertTrue(compiled.search("/petpet帮助"))
        self.assertTrue(compiled.search("petpet帮助"))
        self.assertTrue(compiled.search("/petpet列表 摸"))
        self.assertTrue(compiled.search("/pp随机"))
        self.assertTrue(compiled.search("petpethelp"))
        # 带空格的写法由 @filter.command 处理，这里不应命中
        self.assertFalse(compiled.search("petpet 帮助"))
        self.assertFalse(compiled.search("petpetxyz"))

    def test_build_keyword_pattern_empty(self):
        """测试无关键字时返回永不匹配的正则。"""
        import re

        self.assertFalse(re.compile(build_keyword_pattern(keywords=())).search("petpet"))

    def test_build_alias_pattern_empty(self):
        """测试无可用别名时返回永不匹配的正则。"""
        import re

        pattern = build_alias_pattern([], command_names=("petpet",))
        self.assertFalse(re.compile(pattern).search("摸头"))


class TestParseCommand(unittest.TestCase):
    """基于真实模板索引测试完整指令解析。"""

    @classmethod
    def setUpClass(cls):
        """加载真实模板索引。"""
        cls.registry = Registry(DATA_DIR)
        cls.registry.load()

    def _lookup(self, key):
        return self.registry.find(key) is not None

    def test_parse_alias_with_at(self):
        """测试 /摸头 @群友 形式。"""
        parsed = parse_command("/摸头 @张三", self._lookup)
        self.assertIsNotNone(parsed)
        keyword, rest, had_prefix = parsed
        self.assertEqual(keyword, "摸头")
        self.assertEqual(rest, "@张三")
        self.assertTrue(had_prefix)

    def test_parse_alias_without_prefix(self):
        """测试裸别名形式。"""
        parsed = parse_command("摸头", self._lookup)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed[0], "摸头")
        self.assertFalse(parsed[2])

    def test_parse_command_name(self):
        """测试 /petpet 模板名 形式。"""
        parsed = parse_command("/petpet 锤 12345678", self._lookup)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed[0], "锤")
        self.assertEqual(parsed[1], "12345678")

    def test_parse_require_prefix(self):
        """测试强制前缀模式。"""
        self.assertIsNone(parse_command("摸头", self._lookup, require_prefix=True))
        self.assertIsNotNone(
            parse_command("/摸头", self._lookup, require_prefix=True)
        )

    def test_parse_unknown_keyword(self):
        """测试未知关键字返回 None。"""
        self.assertIsNone(parse_command("/不存在的模板xyz", self._lookup))

    def test_parse_concatenated_command(self):
        """测试 /petpet帮助、/petpet列表 这类无空格写法。"""
        lookup = lambda key: key in ("摸头", "锤") or key in ("帮助", "列表", "随机")
        parsed = parse_command("/petpet帮助", lookup)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed[0], "帮助")
        parsed = parse_command("petpet列表 摸", lookup)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed[0], "列表")
        self.assertEqual(parsed[1], "摸")
        parsed = parse_command("/pp随机", lookup)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed[0], "随机")
        # 无空格但后缀不是合法关键字时不应命中
        self.assertIsNone(parse_command("/petpetxyz", lookup))

    def test_parse_empty(self):
        """测试空文本返回 None。"""
        self.assertIsNone(parse_command("", self._lookup))
        self.assertIsNone(parse_command("/", self._lookup))


class TestTemplateText(unittest.TestCase):
    def test_defaults_and_user_captions(self):
        self.assertEqual(resolve_text("阿尼亚喜欢$txt1[这个]", {"to": "目标"}, legacy=True), "阿尼亚喜欢这个")
        self.assertEqual(resolve_text("$to说$txt1[你好]", {"to": "甲", "txt1": "$from"}, legacy=True), "甲说$from")
        self.assertEqual(resolve_text("${0:-${to:大家}}", {"to": "目标"}), "目标")
        self.assertEqual(resolve_text("${0:-默认} / ${1:-第二槽}", {"1": "${0}"}), "默认 / ${0}")


if __name__ == "__main__":
    unittest.main()
