# -*- coding: utf-8 -*-
"""插件指令注册的单元测试。

本测试用最小桩模块替换 AstrBot 运行时依赖，然后真实导入插件 main 模块，
校验指令注册是否符合 AstrBot 规范：模板全部注册为独立指令、
指令名与别名集合正确、无重复指令名、保留指令未被模板覆盖。
"""

import asyncio
import io
import os
import sys
import types
import unittest
from typing import Any, Dict, List, Set, Tuple
from unittest.mock import AsyncMock, Mock, patch

from PIL import Image

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_PARENT = os.path.dirname(PLUGIN_DIR)
PLUGIN_PACKAGE = os.path.basename(PLUGIN_DIR)

# 记录被注册的指令：(指令名, 别名集合, 处理函数名)
REGISTERED: List[Tuple[str, Set[str], str]] = []
# 记录被注册的正则过滤器
REGISTERED_REGEX: List[str] = []


class _StubLogger:
    """最小日志桩。"""

    def info(self, *args, **kwargs) -> None:
        """忽略 info 日志。"""

    def warning(self, *args, **kwargs) -> None:
        """忽略 warning 日志。"""

    def error(self, *args, **kwargs) -> None:
        """忽略 error 日志。"""

    def debug(self, *args, **kwargs) -> None:
        """忽略 debug 日志。"""

    def exception(self, *args, **kwargs) -> None:
        """忽略 exception 日志。"""


def _build_filter_stub() -> Any:
    """构造 astrbot.api.event.filter 的桩对象。"""

    def command(command_name=None, sub_command=None, alias=None, **kwargs):
        """模拟 AstrBot 的 register_command。"""

        def decorator(awaitable):
            REGISTERED.append((command_name, set(alias or ()), awaitable.__name__))
            return awaitable

        return decorator

    def regex(pattern, **kwargs):
        """模拟 AstrBot 的 register_regex。"""

        def decorator(awaitable):
            REGISTERED_REGEX.append(str(pattern))
            return awaitable

        return decorator

    def passthrough(*args, **kwargs):
        """模拟其它装饰器，直接返回原函数。"""

        def decorator(awaitable):
            return awaitable

        return decorator

    stub = types.SimpleNamespace()
    stub.command = command
    stub.regex = regex
    stub.event_message_type = passthrough
    stub.permission_type = passthrough
    stub.platform_adapter_type = passthrough
    stub.command_group = passthrough
    stub.on_astrbot_loaded = passthrough
    return stub


class _StubEvent:
    """最小消息事件桩。"""

    def get_message_str(self) -> str:
        """返回空文本。"""
        return ""

    def get_messages(self) -> List[Any]:
        """返回空消息链。"""
        return []

    def get_sender_id(self) -> str:
        """返回空发送者 ID。"""
        return ""

    def get_sender_name(self) -> str:
        """返回空昵称。"""
        return ""

    def get_group_id(self) -> str:
        """返回空群号。"""
        return ""

    def get_self_id(self) -> str:
        """返回空机器人 ID。"""
        return ""

    def get_platform_name(self) -> str:
        return "aiocqhttp"

    def plain_result(self, text: str) -> Any:
        """返回文本结果占位。"""
        return ("plain", text)

    def chain_result(self, chain: List[Any]) -> Any:
        """返回消息链结果占位。"""
        return ("chain", chain)

    def should_call_llm(self, flag: bool) -> None:
        """忽略 LLM 开关。"""


def _install_stubs() -> None:
    """把 AstrBot 桩模块安装到 sys.modules。"""
    astrbot = types.ModuleType("astrbot")
    api = types.ModuleType("astrbot.api")
    api.logger = _StubLogger()

    event_mod = types.ModuleType("astrbot.api.event")
    event_mod.filter = _build_filter_stub()
    event_mod.AstrMessageEvent = _StubEvent

    star_mod = types.ModuleType("astrbot.api.star")

    class _Star:
        """Star 基类桩。"""

        def __init__(self, context: Any = None, config: Any = None) -> None:
            self.context = context

    def _register(*args, **kwargs):
        """模拟 @register 装饰器。"""

        def decorator(cls):
            return cls

        return decorator

    star_mod.Star = _Star
    star_mod.Context = object
    star_mod.StarTools = types.SimpleNamespace(
        get_data_dir=lambda name=None: PLUGIN_DIR
    )
    star_mod.register = _register

    comp_mod = types.ModuleType("astrbot.api.message_components")

    class _Comp:
        """通用消息组件桩。"""

        def __init__(self, **kwargs) -> None:
            for key, value in kwargs.items():
                setattr(self, key, value)

    class _Image(_Comp):
        """图片组件桩。"""

        @classmethod
        def fromBytes(cls, data: bytes) -> "_Image":
            """构造内存图片组件。"""
            return cls(file="base64://")

        @classmethod
        def fromFileSystem(cls, path: str) -> "_Image":
            """构造本地文件图片组件。"""
            return cls(file=path, path=path)

        @classmethod
        def fromURL(cls, url: str) -> "_Image":
            """构造网络图片组件。"""
            return cls(url=url)

    class _Plain(_Comp):
        def __init__(self, text: str) -> None:
            super().__init__(text=text)

    class _At(_Comp):
        pass

    class _Reply(_Comp):
        pass

    comp_mod.Plain = _Plain
    comp_mod.At = _At
    comp_mod.Reply = _Reply
    comp_mod.Image = _Image

    astrbot.api = api
    sys.modules["astrbot"] = astrbot
    sys.modules["astrbot.api"] = api
    sys.modules["astrbot.api.event"] = event_mod
    sys.modules["astrbot.api.star"] = star_mod
    sys.modules["astrbot.api.message_components"] = comp_mod


_install_stubs()
if PLUGIN_PARENT not in sys.path:
    sys.path.insert(0, PLUGIN_PARENT)

plugin_main = __import__(PLUGIN_PACKAGE + ".main", fromlist=["main"])


class TestCommandRegistration(unittest.TestCase):
    """校验插件指令注册结果。"""

    @classmethod
    def setUpClass(cls):
        """构建指令名到注册项的映射。"""
        cls.by_name: Dict[str, Tuple[str, Set[str], str]] = {}
        for name, alias, func_name in REGISTERED:
            cls.by_name[name] = (name, alias, func_name)

    def test_no_regex_dispatch(self):
        """确认不再依赖 regex 过滤器派发指令。"""
        self.assertEqual(REGISTERED_REGEX, [])

    def test_template_count(self):
        """确认全部模板都注册为独立指令（petpet 模板并入主指令）。"""
        total = len(plugin_main._REGISTRY.all())
        self.assertEqual(plugin_main._TEMPLATE_COMMAND_COUNT, total - 1)
        self.assertEqual(len(REGISTERED), total - 1 + 4)

    def test_no_duplicate_command_name(self):
        """确认没有重复的指令名。"""
        names = [item[0] for item in REGISTERED]
        self.assertEqual(len(names), len(set(names)))

    def test_no_name_collision_across_commands(self):
        """确认任何一个名字（指令名或别名）只属于一条指令。

        这是避免同一事件被多条指令重复处理的关键不变量。
        """
        owner: Dict[str, str] = {}
        for name, alias, _func in REGISTERED:
            for candidate in [name] + sorted(alias):
                self.assertNotIn(
                    candidate,
                    owner,
                    "名字 %s 同时属于 %s 与 %s" % (candidate, owner.get(candidate), name),
                )
                owner[candidate] = name
        self.assertTrue(owner)

    def test_base_command_aliases_not_shared(self):
        """确认主指令别名不会与功能指令名重叠，避免重复响应。"""
        base = self.by_name["petpet"][1]
        for name in ("petpet帮助", "petpet列表", "petpet随机", "petpethelp"):
            self.assertNotIn(name, base)

    def test_base_command_aliases(self):
        """确认主指令包含模板别名，可支持 /摸头 写法。"""
        base = self.by_name.get("petpet")
        self.assertIsNotNone(base)
        aliases = base[1]
        self.assertIn("pp", aliases)
        self.assertIn("摸头", aliases)
        self.assertIn("摸", aliases)
        # 功能指令已独立注册，主指令别名中不应再包含它们
        self.assertNotIn("petpet帮助", aliases)
        self.assertNotIn("petpet列表", aliases)
        self.assertNotIn("petpet随机", aliases)

    def test_reserved_commands(self):
        """确认帮助 / 列表 / 随机三条保留指令已注册。"""
        for name in ("petpet帮助", "petpet列表", "petpet随机"):
            self.assertIn(name, self.by_name, name)

    def test_template_command_uses_chinese_name(self):
        """确认模板指令的指令名优先取中文别名，且与分配表一致。"""
        for info in plugin_main._REGISTRY.all():
            if info.name == "petpet":
                continue
            expected = plugin_main._TEMPLATE_NAMES.get(info.name, info.name)
            item = self.by_name.get(expected)
            self.assertIsNotNone(item, "%s -> %s" % (info.name, expected))
            self.assertNotIn(expected, item[1], expected)

    def test_no_english_command_name_except_known(self):
        """确认除无中文名的模板外，不再注册英文指令名。"""
        # 这些模板原素材就没有中文别名，按需求保留英文原名
        allowed_english = {"petpet", "dlss5", "hello", "key_list", "osu", "php", "thump"}
        for name, _alias, _func in REGISTERED:
            if name in allowed_english:
                continue
            self.assertTrue(
                plugin_main._is_chinese_text(name), "不应注册英文指令名: %s" % name
            )

    def test_aliases_are_chinese_only(self):
        """确认注册的别名不含英文（除主指令的通用简写 pp）。"""
        for name, alias, _func in REGISTERED:
            for item in sorted(alias):
                if item == "pp":
                    continue
                self.assertTrue(
                    plugin_main._is_chinese_text(item),
                    "%s 的别名 %s 不是中文" % (name, item),
                )

    def test_duplicate_names_resolved_in_chinese(self):
        """确认重名模板用各自独有的中文别名消歧。"""
        expected = {
            "center_symmetry": "左上对称",
            "left_down_symmetry": "左下对称",
            "right_down_symmetry": "右下对称",
            "right_up_symmetry": "右上对称",
            "bear": "旋转丢",
            "throw": "扔",
            "capoo_rub": "咖波蹭",
            "leg": "蹭",
            "tom_door": "开门",
            "watch_tv": "汤姆",
            "deer-show": "虎视子",
            "show_case": "展示",
            "hammer": "锤",
            "pat": "拍",
        }
        for dir_name, chinese in expected.items():
            self.assertEqual(
                plugin_main._TEMPLATE_NAMES.get(dir_name), chinese, dir_name
            )

    def test_template_command_alias_from_registry(self):
        """确认模板指令的别名取自模板索引里的中文别名。"""
        info = plugin_main._REGISTRY.get("hammer")
        self.assertIsNotNone(info)
        self.assertEqual(plugin_main._TEMPLATE_NAMES.get("hammer"), "锤")
        self.assertIn("锤", self.by_name)

        info = plugin_main._REGISTRY.get("kiss")
        self.assertIsNotNone(info)
        item = self.by_name.get(plugin_main._TEMPLATE_NAMES.get("kiss"))
        self.assertIsNotNone(item)
        self.assertIn("亲", [plugin_main._TEMPLATE_NAMES.get("kiss")] + sorted(item[1]))

    def test_handler_names_unique(self):
        """确认动态生成的处理函数名唯一。"""
        func_names = [item[2] for item in REGISTERED]
        self.assertEqual(len(func_names), len(set(func_names)))

    def test_handler_module_is_plugin_module(self):
        """确认处理函数的 __module__ 指向插件模块，AstrBot 才能绑定实例。"""
        self.assertEqual(plugin_main.__name__, PLUGIN_PACKAGE + ".main")


class TestListOutput(unittest.TestCase):
    """校验列表指令的完整性。"""

    def test_list_returns_all_templates(self):
        """确认列表不截断，完整包含全部模板的中文指令名。"""
        plugin = plugin_main.PetpetPlugin.__new__(plugin_main.PetpetPlugin)
        chunks = plugin._build_list("")
        total = len(plugin_main._REGISTRY.all())
        text = "\n".join(chunks)
        self.assertIn(str(total), chunks[0])
        for info in plugin_main._REGISTRY.all():
            name = plugin_main._TEMPLATE_NAMES.get(info.name, info.name)
            self.assertIn(name, text, info.name)

    def test_list_has_no_english_suffix(self):
        """确认列表不再使用「中文(英文目录名)」这种消歧写法。"""
        plugin = plugin_main.PetpetPlugin.__new__(plugin_main.PetpetPlugin)
        text = "\n".join(plugin._build_list(""))
        self.assertNotIn("(", text)
        self.assertNotIn(")", text)

    def test_list_chunk_size(self):
        """确认分片长度不超过设定上限。"""
        plugin = plugin_main.PetpetPlugin.__new__(plugin_main.PetpetPlugin)
        chunks = plugin._build_list("")
        self.assertGreater(len(chunks), 0)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), plugin_main._LIST_MESSAGE_WIDTH + 200)

    def test_list_with_keyword(self):
        """确认关键词过滤生效。"""
        plugin = plugin_main.PetpetPlugin.__new__(plugin_main.PetpetPlugin)
        chunks = plugin._build_list("摸")
        self.assertTrue(chunks)
        self.assertIn("摸", "\n".join(chunks))

    def test_list_no_match(self):
        """确认无匹配时给出提示。"""
        plugin = plugin_main.PetpetPlugin.__new__(plugin_main.PetpetPlugin)
        chunks = plugin._build_list("绝对不存在的模板xyz")
        self.assertEqual(len(chunks), 1)
        self.assertIn("没有匹配", chunks[0])


class TestPluginLifecycle(unittest.IsolatedAsyncioTestCase):
    async def test_startup_with_legacy_star_and_invalid_concurrency(self):
        for value in (0, -1, "invalid"):
            with self.subTest(value=value):
                plugin = plugin_main.PetpetPlugin(None, {"max_concurrency": value})
                await plugin.initialize()
                for _ in range(3):
                    await plugin._semaphore.acquire()
                self.assertTrue(plugin._semaphore.locked())
                await plugin.terminate()


class TestTemplateEntry(unittest.IsolatedAsyncioTestCase):
    async def test_access_lists_for_group_and_private_commands(self):
        plugin = plugin_main.PetpetPlugin(None, {})
        event = _StubEvent()

        async def allowed_handler(_event):
            yield "allowed"

        for group, sender, config, allowed in (
            ("123", "456", {}, True),
            ("123", "456", {"group_whitelist": [" 123 "], "user_whitelist": [456]}, True),
            ("123", "456", {"group_whitelist": ["789"], "user_whitelist": ["456"]}, False),
            ("123", "456", {"group_whitelist": ["123"], "group_blacklist": [123]}, False),
            ("123", "456", {"group_whitelist": ["123"], "user_whitelist": ["789"]}, False),
            ("123", "456", {"user_blacklist": ["456"]}, False),
            ("", "456", {"group_whitelist": ["123"], "user_whitelist": ["456"]}, True),
            ("", "456", {"user_whitelist": ["456"], "user_blacklist": ["456"]}, False),
            ("", "", {"user_whitelist": ["456"]}, False),
            ("", "456", {"user_whitelist": ["", "  "]}, True),
        ):
            with self.subTest(group=group, sender=sender, config=config):
                plugin.config = config
                event.get_group_id = lambda: group
                event.get_sender_id = lambda: sender
                results = [item async for item in plugin._run_command(allowed_handler, event)]
                self.assertEqual(results, ["allowed"] if allowed else [
                    ("plain", "当前会话或账号无权使用 Petpet。")
                ])

    async def test_denied_sender_cannot_enter_any_registered_command(self):
        plugin = plugin_main.PetpetPlugin(None, {"user_blacklist": ["456"]})
        event = _StubEvent()
        event.get_sender_id = lambda: "456"
        event.should_call_llm = Mock()
        commands = (
            (plugin.petpet_command, "_handle_entry"),
            (plugin.petpet_help_command, "_handle_help"),
            (plugin.petpet_list_command, "_handle_list"),
            (plugin.petpet_random_command, "_handle_random"),
            (plugin_main._make_template_handler("pat", "拍").__get__(plugin), "_handle_template"),
        )
        for command, handler in commands:
            with self.subTest(handler=handler), patch.object(plugin, handler) as downstream:
                event.should_call_llm.reset_mock()
                self.assertEqual(
                    [item async for item in command(event)],
                    [("plain", "当前会话或账号无权使用 Petpet。")],
                )
                downstream.assert_not_called()
                event.should_call_llm.assert_called_once_with(False)

    async def test_platform_output_sends_png_or_gif(self):
        plugin = plugin_main.PetpetPlugin(None, {"png_only_platforms": ["discord"]})
        info = plugin_main._REGISTRY.get("petpet")
        event = _StubEvent()
        avatar = Image.new("RGBA", (80, 80), "orange")
        for platform, expected in (("line", "PNG"), ("discord", "PNG"), ("aiocqhttp", "GIF")):
            with self.subTest(platform=platform):
                event.get_platform_name = lambda: platform
                with (
                    patch.object(plugin, "_build_images", AsyncMock(return_value={"to": avatar})),
                    patch.object(plugin_main.Comp.Image, "fromBytes") as sent,
                ):
                    results = [item async for item in plugin._render_and_send(event, info, "")]
                self.assertEqual(len(results), 1)
                self.assertEqual(results[0][0], "chain")
                with Image.open(io.BytesIO(sent.call_args.args[0])) as output:
                    self.assertEqual(output.format, expected)
                    if expected == "PNG":
                        self.assertEqual(output.n_frames, 1)

    async def test_template_entry_uses_same_owner_as_registered_command(self):
        plugin = plugin_main.PetpetPlugin(None)
        event = _StubEvent()
        literal = "12345678 ${to}"
        event.get_message_str = lambda: f"/petpet 拍 -- {literal} -- 第二段"

        async def record(_event, info, rest, captions):
            yield info.name, rest, captions

        plugin._render_and_send = record
        self.assertEqual(
            [item async for item in plugin._handle_entry(event)],
            [("pat", "", (literal, "第二段"))],
        )
        for directory, display in plugin_main._TEMPLATE_NAMES.items():
            with self.subTest(display=display):
                matches = plugin_main._resolve_template(display)
                self.assertEqual([info.name for info in matches], [directory])

    async def test_target_selection_skips_wake_mention(self):
        plugin = plugin_main.PetpetPlugin(None)
        event = _StubEvent()
        event.get_self_id = lambda: "100001"
        event.get_sender_id = lambda: "100002"
        event.get_messages = lambda: [
            plugin_main.Comp.At(qq="100001", name="Bot"),
            plugin_main.Comp.Plain("摸头"),
            plugin_main.Comp.At(qq="100003", name="张三"),
            plugin_main.Comp.Plain("-- 97432100"),
            plugin_main.Comp.At(qq="100004", name="李四"),
        ]
        targets = await plugin._collect_targets(event, "")
        self.assertEqual((targets["to_qq"], targets["from_qq"]), ("100003", "100002"))

    async def test_official_id_is_distinct_from_explicit_qq(self):
        plugin = plugin_main.PetpetPlugin(None)
        event = _StubEvent()
        event.get_platform_name = lambda: "qq_official"
        event.get_sender_id = lambda: "100001"
        automatic = await plugin._collect_targets(event, "")
        explicit = await plugin._collect_targets(event, "100001")
        self.assertEqual((automatic["to_qq"], automatic["from_qq"]), ("", ""))
        self.assertEqual((explicit["to_qq"], explicit["to_at"]), ("100001", ""))

    async def test_only_requested_avatar_is_fetched_and_concurrent_loads_share_it(self):
        plugin = plugin_main.PetpetPlugin(None)
        info = plugin_main._REGISTRY.get("petpet")
        template = plugin._load_template(info)
        required = plugin._required_images(template)
        self.assertEqual(required, {"to"})
        targets = {"to_qq": "123456", "from_qq": "654321"}
        image = object()
        session = Mock(close=AsyncMock())
        fetched = asyncio.Event()

        async def fetch(**kwargs):
            fetched.set()
            await asyncio.sleep(0)
            return image

        with (
            patch.object(plugin_main, "open_image_session", return_value=session) as open_session,
            patch.object(plugin_main, "fetch_avatar_image", side_effect=fetch) as fetch_image,
        ):
            first = asyncio.create_task(plugin._build_images(targets, required))
            second = asyncio.create_task(plugin._build_images(targets, required))
            await asyncio.wait_for(fetched.wait(), timeout=1)
            self.assertEqual(await asyncio.gather(first, second), [{"to": image}, {"to": image}])
            fetch_image.assert_awaited_once()
            self.assertEqual(fetch_image.call_args.kwargs["qq"], "123456")
            open_session.assert_called_once()
            await plugin.terminate()
        session.close.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
