"""AstrBot Petpet 插件主入口。

复刻 Petpet 头像动图生成能力：接收聊天指令，抓取目标用户头像或消息图片，
按模板合成动图或静态图，并把结果回发到当前聊天流。
"""

from __future__ import annotations

import asyncio
import io
import os
import re
import random as _random
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register
import astrbot.api.message_components as Comp
from PIL import Image

from .petpet.avatar import AvatarCache, decode_image, fetch_avatar_image
from .petpet.imageutil import encode_png
from .petpet.media import (
    MediaError,
    download_image,
    open_image_session,
    read_image_reference,
    run_image_worker,
    wait_image_task,
)
from .petpet.dispatch import (
    COMMAND_NAMES,
    DEFAULT_PREFIXES,
    HELP_KEYWORDS,
    LIST_KEYWORDS,
    RANDOM_KEYWORDS,
    extract_qq,
    parse_command,
    split_captions,
    split_first_token,
    strip_at_text,
    strip_emoji,
    strip_prefix,
)
from .petpet.registry import Registry, TemplateInfo
from .petpet.render_v1 import render_v1
from .petpet.render_v4 import render_v4
from .petpet.template_v1 import load_template_v1
from .petpet.template_v4 import load_template_v4
from .petpet.types import RenderResult, TemplateV4

PLUGIN_NAME = "astrbot_plugin_petpet"

_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(_PLUGIN_DIR, "data", "xmmt.dituon.petpet")

# 帮助信息中展示的常用模板示例。
_HELP_SAMPLES = "摸头 亲 抱 锤 舔 丢 戳 揉 打 举牌"

# 功能指令的指令名与别名，模板指令不得占用，避免一个名字命中多条指令。
# 仅保留中文写法，不再提供 petpethelp / pplist 这类英文简写。
_HELP_COMMAND_NAMES = ("petpet帮助", "pp帮助")
_LIST_COMMAND_NAMES = ("petpet列表", "pp列表")
_RANDOM_COMMAND_NAMES = ("petpet随机", "pp随机")

# 已被保留指令占用的名称，不再作为模板指令名或模板别名。
_RESERVED_COMMAND_NAMES = frozenset(
    set(COMMAND_NAMES)
    | set(_HELP_COMMAND_NAMES)
    | set(_LIST_COMMAND_NAMES)
    | set(_RANDOM_COMMAND_NAMES)
)

# 列表指令的排版参数。
_LIST_LINE_WIDTH = 64
_LIST_MESSAGE_WIDTH = 700


def _bootstrap_registry() -> Registry:
    """在模块导入阶段构建模板索引。

    导入期失败不会抛出，只会退化为空索引，避免影响插件加载。

    Returns:
        已加载的 Registry 实例。
    """
    registry = Registry(DATA_DIR)
    try:
        count = registry.load()
        logger.info("[petpet] 模板索引加载完成，共 %s 个模板", count)
    except Exception as exc:  # noqa: BLE001 - 导入期必须兜底
        logger.error("[petpet] 模板索引加载失败: %s", exc)
    return registry


_REGISTRY: Registry = _bootstrap_registry()


def _is_chinese_text(text: str) -> bool:
    """判断文本中是否包含中文字符。

    Args:
        text: 待判定的文本。

    Returns:
        含至少一个中文字符时返回 True。
    """
    return any("\u4e00" <= char <= "\u9fff" for char in text)


def _collect_template_aliases(info: TemplateInfo) -> set:
    """汇总某个模板可用于指令注册的中文别名集合。

    只保留中文别名，英文别名（模板目录名、ZUN 等）不再注册，
    保证对外只暴露中文指令。

    Args:
        info: 模板索引信息。

    Returns:
        去掉目录名、空值、表情符号与非中文项后的别名集合。
    """
    aliases = set()
    for alias in info.aliases or []:
        text = strip_emoji(str(alias)).strip()
        if not text or text == info.name:
            continue
        if not _is_chinese_text(text):
            continue
        aliases.add(text)
    return aliases


def _plan_template_names() -> Dict[str, str]:
    """为每个模板分配唯一的中文指令名。

    分配策略：按候选别名数量从少到多处理（最受约束者优先），每个模板在自己的
    中文别名中挑选竞争最少的一个。这样可以最大化拿到中文名的模板数量。若某模板
    的全部中文别名都已被占用（例如 hammer 与 thump 的中文别名都只有「锤」），
    则保留其英文目录名，不臆造中文名。

    Args:
        无。

    Returns:
        字典：模板目录名 -> 指令名（同时也是列表中的展示名）。
    """
    try:
        infos = sorted(_REGISTRY.all(), key=lambda item: item.name)
    except Exception as exc:  # noqa: BLE001 - 索引异常时退化为空表
        logger.error("[petpet] 规划模板指令名失败: %s", exc)
        return {}

    candidates: Dict[str, List[str]] = {}
    usage: Dict[str, int] = {}
    for info in infos:
        names = sorted(_collect_template_aliases(info))
        candidates[info.name] = names
        for name in names:
            usage[name] = usage.get(name, 0) + 1

    claimed = set(_RESERVED_COMMAND_NAMES)
    # 预先锁定全部英文目录名，保证任何模板都能安全回退到自己的目录名
    for info in infos:
        claimed.add(info.name)

    # 候选越少越先分配，避免稀缺的中文名被候选多的模板抢占
    order = sorted(infos, key=lambda item: (len(candidates[item.name]), item.name))
    remaining = [item.name for item in order]

    assigned: Dict[str, str] = {}
    for info in order:
        remaining.remove(info.name)
        free = [name for name in candidates[info.name] if name not in claimed]
        if not free:
            assigned[info.name] = info.name
            continue
        # 竞争最少的中文名优先；其次选独占度最高的（被越少模板声明越好），
        # 再按长度与字典序，保证结果稳定可复现
        free.sort(
            key=lambda name: (
                sum(1 for other in remaining if name in candidates[other]),
                usage.get(name, 0),
                len(name),
                name,
            )
        )
        chosen = free[0]
        claimed.add(chosen)
        assigned[info.name] = chosen
    return assigned


# 模板目录名 -> 中文指令名（无中文别名时沿用英文目录名）。
_TEMPLATE_NAMES: Dict[str, str] = _plan_template_names()


def _plan_command_registration():
    """规划指令名与别名的唯一归属。

    指令名取自 _TEMPLATE_NAMES（优先中文），别名取该模板其余未被占用的中文别名，
    保证任何一个名字都只会命中一条指令，避免同一事件被多条指令重复处理。

    Returns:
        二元组 (模板指令计划, 主指令别名集合)。
        模板指令计划为 [(TemplateInfo, 指令名, 别名集合), ...]。
    """
    infos = sorted(_REGISTRY.all(), key=lambda item: item.name)
    claimed = set(_RESERVED_COMMAND_NAMES)

    # 主指令 petpet 需要兼容 /摸头 这类写法，优先占用 petpet 模板的中文别名
    base_aliases = set()
    petpet_info = _REGISTRY.get("petpet")
    if petpet_info is not None:
        for alias in sorted(_collect_template_aliases(petpet_info)):
            if alias in claimed:
                continue
            claimed.add(alias)
            base_aliases.add(alias)

    # 先锁定全部模板指令名，避免被其它模板当作别名占用
    for info in infos:
        if info.name in _RESERVED_COMMAND_NAMES:
            continue
        claimed.add(_TEMPLATE_NAMES.get(info.name, info.name))

    # 再逐个模板分配未被占用的中文别名
    plan = []
    for info in infos:
        if info.name in _RESERVED_COMMAND_NAMES:
            continue
        command_name = _TEMPLATE_NAMES.get(info.name, info.name)
        aliases = set()
        for alias in sorted(_collect_template_aliases(info)):
            if alias in claimed or alias == command_name:
                continue
            claimed.add(alias)
            aliases.add(alias)
        plan.append((info, command_name, aliases))
    return plan, base_aliases


_COMMAND_PLAN, _BASE_TEMPLATE_ALIASES = _plan_command_registration()

# 主指令 petpet 的完整别名集合：通用简写 + petpet 模板自身的中文别名。
_BASE_COMMAND_ALIASES = {"pp"} | _BASE_TEMPLATE_ALIASES
_REGISTERED_TEMPLATE_NAMES = {
    name.casefold(): info
    for info, command_name, aliases in _COMMAND_PLAN
    for name in {command_name} | aliases
}
_PETPET_TEMPLATE = _REGISTRY.get("petpet")
if _PETPET_TEMPLATE is not None:
    _REGISTERED_TEMPLATE_NAMES.update(
        (alias.casefold(), _PETPET_TEMPLATE) for alias in _BASE_TEMPLATE_ALIASES
    )


def _resolve_template(keyword: str) -> List[TemplateInfo]:
    exact = _REGISTERED_TEMPLATE_NAMES.get(keyword.casefold()) or _REGISTRY.get(keyword)
    return [exact] if exact else _REGISTRY.candidates(keyword)


@register(
    PLUGIN_NAME,
    "weskongxing",
    "Petpet 头像动图生成插件，支持上百种模板",
    "v1.2.3",
    "",
)
class PetpetPlugin(Star):
    """Petpet 插件主体。

    负责指令解析、目标头像获取、模板渲染与结果发送。
    """

    def __init__(self, context: Context, config: Optional[Any] = None) -> None:
        """初始化插件实例。

        Args:
            context: AstrBot 上下文对象。
            config: 由 AstrBot 注入的插件配置对象，可为 None。
        """
        super().__init__(context)
        self.config = config if config is not None else {}

        try:
            max_concurrency = int(self._cfg_get("max_concurrency", 3))
            if max_concurrency < 1:
                raise ValueError("max_concurrency must be positive")
        except (TypeError, ValueError, OverflowError):
            logger.warning("[petpet] max_concurrency 无效，使用默认值 3")
            max_concurrency = 3
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._cache = AvatarCache(
            max_items=self._cfg_int("avatar_cache_size", 256),
            ttl=self._cfg_int("avatar_cache_ttl", 1800),
        )
        self._template_cache: "OrderedDict[str, Any]" = OrderedDict()
        self._template_lock = threading.Lock()
        self._session = None
        self._stopping = False
        self._avatar_tasks: dict[tuple[str, int], asyncio.Task] = {}
        self._template_cache_size = max(1, self._cfg_int("template_cache_size", 4))
        self._avatar_side = max(0, self._cfg_int("avatar_max_side", 640))
        self._reply_text = self._cfg_bool("reply_with_text", True)
        self._send_avatar_at = self._cfg_bool("at_target_in_reply", True)
        self._max_output_bytes = max(1, self._cfg_int("max_output_mb", 8)) * 1024 * 1024

    # ------------------------------------------------------------------
    # 配置读取辅助
    # ------------------------------------------------------------------
    def _cfg_get(self, key: str, default: Any = None) -> Any:
        """读取插件配置项。

        Args:
            key: 配置键名。
            default: 缺省值。

        Returns:
            配置值，缺失或异常时返回 default。
        """
        try:
            if self.config is None:
                return default
            if hasattr(self.config, "get"):
                value = self.config.get(key, default)
            else:
                value = getattr(self.config, key, default)
            return default if value is None else value
        except Exception:  # noqa: BLE001 - 配置读取必须兜底
            return default

    def _cfg_int(self, key: str, default: int) -> int:
        """读取整数配置项。

        Args:
            key: 配置键名。
            default: 缺省值。

        Returns:
            整数值。
        """
        try:
            return int(self._cfg_get(key, default))
        except (TypeError, ValueError):
            return default

    def _cfg_bool(self, key: str, default: bool) -> bool:
        """读取布尔配置项。

        Args:
            key: 配置键名。
            default: 缺省值。

        Returns:
            布尔值。
        """
        value = self._cfg_get(key, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on", "是")
        return bool(value)

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    async def initialize(self) -> None:
        """插件加载后的异步初始化钩子。"""
        logger.info(
            "[petpet] 插件初始化完成，模板总数 %s", len(_REGISTRY.all())
        )

    async def terminate(self) -> None:
        """插件卸载或重载时的清理钩子。"""
        self._stopping = True
        tasks = list(self._avatar_tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._session is not None:
            await self._session.close()
            self._session = None
        await run_image_worker(self._clear_template_cache)
        self._cache.clear()
        logger.info("[petpet] 插件资源已释放")

    def _clear_template_cache(self) -> None:
        with self._template_lock:
            self._template_cache.clear()

    def _image_session(self):
        if self._stopping:
            raise MediaError("插件正在重载，请稍后重试。")
        if self._session is None:
            self._session = open_image_session()
        return self._session

    # ------------------------------------------------------------------
    # 指令注册
    # ------------------------------------------------------------------
    def _allowed_by_lists(self, scope: str, identity: str) -> bool:
        def ids(key: str) -> set[str]:
            configured = self._cfg_get(f"{scope}_{key}", [])
            if not isinstance(configured, list):
                return set()
            return {
                str(item).strip()
                for item in configured
                if type(item) in (str, int) and str(item).strip()
            }

        whitelist = ids("whitelist")
        return identity not in ids("blacklist") and (
            not whitelist or identity in whitelist
        )

    async def _run_command(self, handler, event: AstrMessageEvent, *args):
        sender = str(event.get_sender_id() or "").strip()
        group = str(event.get_group_id() or "").strip()
        if not self._allowed_by_lists("user", sender) or (
            group and not self._allowed_by_lists("group", group)
        ):
            event.should_call_llm(False)
            yield event.plain_result("当前会话或账号无权使用 Petpet。")
            return

        async for result in handler(event, *args):
            yield result

    @filter.command(
        command_name="petpet",
        alias=_BASE_COMMAND_ALIASES,
        desc="Petpet 表情工坊主指令，用法：/petpet 模板名 [@群友]",
    )
    async def petpet_command(self, event: AstrMessageEvent):
        """Petpet 主指令：/petpet 模板名 [@群友]。

        同时兼容 /petpet帮助、/petpet列表、/petpet随机 与 /摸头 这类写法。

        Args:
            event: 消息事件。

        Yields:
            需要发送的消息结果。
        """
        async for result in self._run_command(self._handle_entry, event):
            yield result

    @filter.command(
        command_name="petpet帮助",
        alias=set(_HELP_COMMAND_NAMES[1:]),
        desc="查看 Petpet 表情插件用法",
    )
    async def petpet_help_command(self, event: AstrMessageEvent):
        """Petpet 帮助指令：/petpet帮助。

        Args:
            event: 消息事件。

        Yields:
            需要发送的消息结果。
        """
        async for result in self._run_command(self._handle_help, event):
            yield result

    @filter.command(
        command_name="petpet列表",
        alias=set(_LIST_COMMAND_NAMES[1:]),
        desc="列出全部 Petpet 表情模板",
    )
    async def petpet_list_command(self, event: AstrMessageEvent):
        """Petpet 列表指令：/petpet列表 [关键词]。

        Args:
            event: 消息事件。

        Yields:
            需要发送的消息结果。
        """
        async for result in self._run_command(self._handle_list, event):
            yield result

    @filter.command(
        command_name="petpet随机",
        alias=set(_RANDOM_COMMAND_NAMES[1:]),
        desc="随机使用一个 Petpet 表情模板",
    )
    async def petpet_random_command(self, event: AstrMessageEvent):
        """Petpet 随机指令：/petpet随机 [@群友]。

        Args:
            event: 消息事件。

        Yields:
            需要发送的消息结果。
        """
        async for result in self._run_command(self._handle_random, event):
            yield result

    # ------------------------------------------------------------------
    # 指令处理
    # ------------------------------------------------------------------
    @staticmethod
    def _read_text(event: AstrMessageEvent) -> str:
        """读取 AstrBot 已处理唤醒前缀的消息文本。"""
        return event.get_message_str() or ""

    @staticmethod
    def _tail_after_token(text: str) -> str:
        """去掉文本中的首个词元（即指令名本身），返回剩余参数。

        Args:
            text: 已清理的消息文本。

        Returns:
            剩余参数字符串。
        """
        body, _ = strip_prefix(strip_at_text(text), DEFAULT_PREFIXES)
        _token, rest = split_first_token(body)
        return rest

    async def _handle_entry(self, event: AstrMessageEvent):
        """处理主指令 petpet。

        支持 /petpet 模板名 [目标]、/petpet帮助、/petpet列表、/petpet随机，
        以及 /摸头 [目标] 这类模板别名写法。

        Args:
            event: 消息事件。

        Yields:
            需要发送的消息结果。
        """
        try:
            text, captions = split_captions(self._read_text(event))
            parsed = parse_command(
                strip_at_text(text),
                bool,
                prefixes=DEFAULT_PREFIXES,
                command_names=COMMAND_NAMES,
            )
            if parsed is None:
                yield event.plain_result(self._build_help())
                event.should_call_llm(False)
                return
            keyword, rest, _had_prefix = parsed

            lowered = keyword.lower()
            if lowered in HELP_KEYWORDS or keyword in HELP_KEYWORDS:
                async for result in self._handle_help(event):
                    yield result
                return
            if lowered in LIST_KEYWORDS or keyword in LIST_KEYWORDS:
                async for result in self._handle_list(event, rest):
                    yield result
                return
            if lowered in RANDOM_KEYWORDS or keyword in RANDOM_KEYWORDS:
                async for result in self._handle_random(event, rest, captions):
                    yield result
                return

            matches = _resolve_template(keyword)
            if not matches:
                yield event.plain_result(
                    "[提示] 没有找到模板「%s」。发送 /petpet列表 查看全部模板。"
                    % strip_emoji(keyword)
                )
                event.should_call_llm(False)
                return
            if len(matches) > 1:
                names = "、".join(_TEMPLATE_NAMES.get(item.name, item.name) for item in matches[:8])
                remaining = f"等 {len(matches)} 个模板" if len(matches) > 8 else ""
                yield event.plain_result(f"[提示] 匹配到多个模板，请指定模板名（{names}{remaining}）。")
                event.should_call_llm(False)
                return

            async for result in self._render_and_send(event, matches[0], rest, captions):
                yield result
            event.should_call_llm(False)
        except Exception as exc:  # noqa: BLE001 - 顶层兜底，避免中断事件流
            logger.error("[petpet] 处理主指令异常: %s", exc, exc_info=True)
            yield event.plain_result("[失败] 生成表情时出现内部错误，请稍后重试。")

    async def _handle_template(self, event: AstrMessageEvent, template_name: str):
        """处理单个模板指令，例如 /摸头 @群友。

        Args:
            event: 消息事件。
            template_name: 模板目录名。

        Yields:
            需要发送的消息结果。
        """
        try:
            info = _REGISTRY.get(template_name)
            if info is None:
                return
            text, captions = split_captions(self._read_text(event))
            rest = self._tail_after_token(text)
            async for result in self._render_and_send(event, info, rest, captions):
                yield result
            event.should_call_llm(False)
        except Exception as exc:  # noqa: BLE001 - 顶层兜底，避免中断事件流
            logger.error(
                "[petpet] 处理模板指令 %s 异常: %s", template_name, exc, exc_info=True
            )
            yield event.plain_result("[失败] 生成表情时出现内部错误，请稍后重试。")

    async def _handle_help(self, event: AstrMessageEvent):
        """处理帮助指令。

        Args:
            event: 消息事件。

        Yields:
            需要发送的消息结果。
        """
        yield event.plain_result(self._build_help())
        event.should_call_llm(False)

    async def _handle_list(self, event: AstrMessageEvent, keyword: str = ""):
        """处理列表指令，完整展示全部模板。

        Args:
            event: 消息事件。
            keyword: 可选的过滤关键词。

        Yields:
            需要发送的消息结果。
        """
        try:
            if not keyword:
                keyword = self._tail_after_token(self._read_text(event))
            for chunk in self._build_list(keyword):
                yield event.plain_result(chunk)
            event.should_call_llm(False)
        except Exception as exc:  # noqa: BLE001
            logger.error("[petpet] 处理列表指令异常: %s", exc, exc_info=True)
            yield event.plain_result("[失败] 生成模板列表时出现内部错误。")

    async def _handle_random(
        self, event: AstrMessageEvent, rest: Optional[str] = None, captions: Tuple[str, ...] = (),
    ):
        """处理随机指令。

        Args:
            event: 消息事件。
            rest: 指令剩余参数（作为目标解析依据）。

        Yields:
            需要发送的消息结果。
        """
        try:
            info = _REGISTRY.random()
            if info is None:
                yield event.plain_result("[失败] 当前没有可用的随机模板。")
                event.should_call_llm(False)
                return
            if rest is None:
                text, captions = split_captions(self._read_text(event))
                rest = self._tail_after_token(text)
            async for result in self._render_and_send(event, info, rest, captions):
                yield result
            event.should_call_llm(False)
        except Exception as exc:  # noqa: BLE001
            logger.error("[petpet] 处理随机指令异常: %s", exc, exc_info=True)
            yield event.plain_result("[失败] 生成随机表情时出现内部错误。")

    # ------------------------------------------------------------------
    # 目标解析与头像获取
    # ------------------------------------------------------------------
    async def _collect_targets(
        self, event: AstrMessageEvent, rest_text: str
    ) -> Dict[str, Any]:
        """解析指令目标，决定 to 与 from 两张图。

        优先级：@群友 > 文本中的 QQ 号 > 消息内的图片 > 引用消息内的图片 >
        引用消息发送者 > 指令发送者本人。

        Args:
            event: 消息事件。
            rest_text: 指令剩余文本。

        Returns:
            包含 to_qq、to_image、from_qq、from_image、to_name、from_name 的字典。
        """
        result: Dict[str, Any] = {
            "to_qq": "",
            "to_image": None,
            "to_at": "",
            "from_qq": "",
            "from_image": None,
            "to_name": "",
            "from_name": "",
        }

        messages: List[Any] = []
        try:
            messages = list(event.get_messages() or [])
        except Exception as exc:  # noqa: BLE001 - 消息链读取失败时降级
            logger.warning("[petpet] 读取消息链失败: %s", exc)

        ats: List[Tuple[str, str]] = []
        direct_images: List[Any] = []
        reply = None
        self_id = str(event.get_self_id() or "")
        onebot = event.get_platform_name() == "aiocqhttp"
        leading = True
        in_caption = False
        for comp in messages:
            if isinstance(comp, Comp.Reply) and reply is None:
                reply = comp
                continue
            if isinstance(comp, Comp.Plain):
                text = str(getattr(comp, "text", "") or "")
                arguments, captions = split_captions(text)
                if arguments:
                    leading = False
                in_caption = in_caption or bool(captions)
                continue
            if isinstance(comp, Comp.At):
                account = str(getattr(comp, "qq", "") or "")
                if (
                    not in_caption and account and account != "all"
                    and not (leading and account == self_id)
                ):
                    ats.append((account, str(getattr(comp, "name", "") or "")))
            elif isinstance(comp, Comp.Image):
                direct_images.append(comp)
            leading = False

        reply_images: List[Any] = []
        reply_id = ""
        reply_name = ""
        if reply is not None:
            reply_id = str(getattr(reply, "sender_id", "") or "")
            reply_name = str(getattr(reply, "sender_nickname", "") or "")
            chain = getattr(reply, "chain", None) or []
            for comp in chain:
                if isinstance(comp, Comp.Image):
                    reply_images.append(comp)

        try:
            sender_id = str(event.get_sender_id() or "")
        except Exception:  # noqa: BLE001
            sender_id = ""
        try:
            sender_name = str(event.get_sender_name() or "")
        except Exception:  # noqa: BLE001
            sender_name = ""

        def platform_qq(account: str) -> str:
            return account if onebot and extract_qq(account) == account else ""

        text_qq = extract_qq(rest_text) or ""
        first_id, first_name = ats[0] if ats else ("", "")
        to_qq = platform_qq(first_id)
        if to_qq:
            result["to_qq"] = to_qq
            result["to_name"] = first_name or (sender_name if first_id == sender_id else "")
        elif text_qq:
            result["to_qq"] = text_qq
            if onebot and text_qq == sender_id:
                result["to_name"] = sender_name
        elif direct_images:
            result["to_image"] = direct_images[0]
        elif reply_images:
            result["to_image"] = reply_images[0]
            result["to_name"] = reply_name
        elif platform_qq(reply_id):
            result["to_qq"] = reply_id
            result["to_name"] = reply_name
        elif not first_id and platform_qq(sender_id):
            result["to_qq"] = sender_id
            result["to_name"] = sender_name
        if onebot:
            result["to_at"] = result["to_qq"]

        if len(ats) > 1:
            result["from_qq"] = platform_qq(ats[1][0])
            result["from_name"] = ats[1][1]
        else:
            result["from_qq"] = platform_qq(sender_id)
            result["from_name"] = sender_name

        if not result["to_name"]:
            result["to_name"] = "ta"
        if not result["from_name"]:
            result["from_name"] = "ta"
        return result

    def _read_local_image(self, reference: str):
        from astrbot.core.utils.astrbot_path import get_astrbot_temp_path

        roots = (Path(get_astrbot_temp_path()).resolve(),)
        return decode_image(read_image_reference(reference, roots), self._avatar_side)

    async def _load_component_image(self, comp: Any, session):
        reference = (
            getattr(comp, "url", None) or getattr(comp, "file", None) or getattr(comp, "path", None)
        )
        if not isinstance(reference, str) or not reference:
            raise MediaError("消息中没有可读取的图片来源。")
        if reference.lower().startswith(("http://", "https://")):
            data = await download_image(reference, session=session)
            return await run_image_worker(decode_image, data, self._avatar_side)
        return await run_image_worker(self._read_local_image, reference)

    async def _fetch_qq(self, qq: str):
        size = self._cfg_int("avatar_size", 640)
        key = (qq, size)
        task = self._avatar_tasks.get(key)
        if task is None:
            task = asyncio.create_task(fetch_avatar_image(
                qq=qq, cache=self._cache, size=size, target=self._avatar_side,
                session=self._image_session(), strict=True,
            ))
            self._avatar_tasks[key] = task
        try:
            return await wait_image_task(task)
        finally:
            if self._avatar_tasks.get(key) is task:
                self._avatar_tasks.pop(key)

    @staticmethod
    def _required_images(template) -> set[str]:
        if isinstance(template, TemplateV4):
            return {slot.key for slot in template.avatars}
        keys = set()
        for element in template.elements:
            if element.type != "image":
                continue
            if key := element.raw.get("key"):
                keys.add(key)
            keys.update(
                item.get("key", "from")
                for item in (element.raw.get("filter") or [])
                if isinstance(item, dict) and item.get("type") == "mirage"
            )
        return keys

    async def _build_images(self, targets: Dict[str, Any], required: set[str]) -> Dict[str, Any]:
        if not required:
            return {}
        images: Dict[str, Any] = {}
        wants_to = bool(required - {"from"})
        wants_from = bool(required & {"from", "random"})

        if wants_to:
            if targets.get("to_image") is not None:
                images["to"] = await self._load_component_image(
                    targets["to_image"], self._image_session(),
                )
            elif targets.get("to_qq"):
                images["to"] = await self._fetch_qq(targets["to_qq"])
        if wants_from or not images:
            from_qq = targets.get("from_qq")
            if from_qq and from_qq == targets.get("to_qq") and "to" in images:
                images["from"] = images["to"]
            elif from_qq:
                try:
                    images["from"] = await self._fetch_qq(from_qq)
                except MediaError:
                    if not images:
                        raise
            elif not images and targets.get("to_image") is not None:
                images["to"] = await self._load_component_image(
                    targets["to_image"], self._image_session(),
                )
            elif not images and targets.get("to_qq") and not wants_to:
                images["to"] = await self._fetch_qq(targets["to_qq"])

        if not images:
            raise MediaError("没有取到可用的头像或图片。请附带图片或回复带图消息。")
        default = images.get("to") or images.get("from")
        if "random" in required:
            images["random"] = _random.choice(list(images.values()))
        for key in required:
            images.setdefault(key, default)
        return images

    # ------------------------------------------------------------------
    # 渲染与发送
    # ------------------------------------------------------------------
    def _load_template(self, info: TemplateInfo) -> Any:
        """按需加载并缓存模板对象。

        Args:
            info: 模板索引信息。

        Returns:
            已解析的 TemplateV4 或 TemplateV1 对象。
        """
        with self._template_lock:
            if self._stopping:
                raise MediaError("插件正在重载，请稍后重试。")
            cached = self._template_cache.get(info.path)
            if cached is not None:
                self._template_cache.move_to_end(info.path)
                return cached
            loader = load_template_v1 if info.format == "v1" else load_template_v4
            template = loader(info.path, info.name)
            self._template_cache[info.path] = template
            if len(self._template_cache) > self._template_cache_size:
                self._template_cache.popitem(last=False)
            return template

    def _render_sync(
        self,
        template,
        images: Dict[str, Any],
        text_context: Dict[str, str],
        png_only: bool = False,
    ):
        """同步渲染入口，供线程池调用。

        Args:
            template: 已加载的模板。
            images: 头像图像字典。
            text_context: 文本变量上下文。

        Returns:
            渲染产物 RenderResult。
        """
        renderer = render_v4 if isinstance(template, TemplateV4) else render_v1
        result = renderer(template, images, text_context)
        if png_only and result.ext == "gif" and result.data:
            with Image.open(io.BytesIO(result.data)) as gif:
                data = encode_png(gif.convert("RGBA"))
            return RenderResult(data, "png", result.width, result.height, 1)
        return result

    def _uses_static_output(self, platform: str) -> bool:
        configured = self._cfg_get("png_only_platforms", [])
        return platform == "line" or (
            isinstance(configured, list) and platform in configured
        )

    async def _render_and_send(
        self, event: AstrMessageEvent, info: TemplateInfo, rest_text: str,
        captions: Tuple[str, ...] = (),
    ):
        """完成一次完整的「解析目标 -> 渲染 -> 回发」流程。

        Args:
            event: 消息事件。
            info: 模板索引信息。
            rest_text: 指令剩余文本。

        Yields:
            需要发送的消息结果。
        """
        if self._semaphore.locked():
            yield event.plain_result("[提示] 表情生成繁忙，请稍后重试。")
            return
        started = time.monotonic()
        try:
            async with self._semaphore:
                template = await run_image_worker(self._load_template, info)
                targets = await self._collect_targets(event, rest_text)
                images = await self._build_images(targets, self._required_images(template))
                text_context = {
                    "to": targets.get("to_name") or "ta",
                    "from": targets.get("from_name") or "ta",
                    "group": str(event.get_group_id() or "本群"),
                    "bot": str(event.get_self_id() or "机娘"),
                }
                for index, caption in enumerate(captions):
                    if caption:
                        text_context[str(index)] = caption
                        text_context[f"txt{index + 1}"] = caption
                if captions and captions[0]:
                    text_context["raw"] = captions[0]
                result = await run_image_worker(
                    self._render_sync, template, images, text_context,
                    self._uses_static_output(event.get_platform_name()),
                )
        except MediaError as exc:
            logger.debug("[petpet] 素材处理失败：%s", exc)
            yield event.plain_result(f"[失败] {exc}")
            return
        except Exception as exc:  # noqa: BLE001 - 渲染失败必须给出友好提示
            logger.error(
                "[petpet] 模板 %s 渲染失败: %s", info.name, exc, exc_info=True
            )
            yield event.plain_result(
                "[失败] 模板「%s」渲染失败，请稍后重试。"
                % (strip_emoji(info.display) or info.name)
            )
            return

        if not result or not result.data:
            yield event.plain_result(
                "[失败] 模板「%s」没有产生有效输出。"
                % (strip_emoji(info.display) or info.name)
            )
            return
        if len(result.data) > self._max_output_bytes:
            yield event.plain_result(
                "[失败] 模板「%s」生成的图片超过 %s MB 上限，已放弃发送。"
                % (
                    strip_emoji(info.display) or info.name,
                    self._max_output_bytes // 1024 // 1024,
                )
            )
            return

        chain: List[Any] = []
        to_at = targets.get("to_at")
        if self._send_avatar_at and to_at:
            chain.append(Comp.At(qq=to_at))
        if self._reply_text:
            cost = int((time.monotonic() - started) * 1000)
            chain.append(
                Comp.Plain(
                    f" {info.display} | {result.width}x{result.height} | "
                    f"{result.frames} 帧 | {cost} ms\n"
                )
            )
        chain.append(Comp.Image.fromBytes(result.data))
        yield event.chain_result(chain)

    # ------------------------------------------------------------------
    # 帮助与列表
    # ------------------------------------------------------------------
    def _build_help(self) -> str:
        """构造帮助文本。

        Returns:
            纯文本帮助信息。
        """
        total = len(_REGISTRY.all())
        return (
            "Petpet 表情插件\n"
            "用法一：/摸头 @群友  （模板别名已注册为标准指令）\n"
            "用法二：/petpet 模板名 @群友\n"
            "用法三：回复一条带图消息并发送 /摸头，即可对图片使用模板\n"
            "用法四：/摸头 12345678  （直接指定 QQ 号）\n"
            "\n"
            f"常用模板：{_HELP_SAMPLES}\n"
            f"/petpet列表  查看全部 {total} 个模板（可用关键词过滤）\n"
            "/petpet随机  随机使用一个模板\n"
            "/petpet帮助  显示本说明\n"
            "\n"
            "说明：未指定目标时默认对自己使用模板；"
            "模板支持文案时，用 -- 分隔，例如 /阿尼亚 -- 蛋糕。"
        )

    def _build_list(self, keyword: str) -> List[str]:
        """构造完整的模板列表文本，必要时自动拆分为多条消息。

        列表不会做数量截断，全部模板都会展示；单条消息过长时会自动分片。

        Args:
            keyword: 可选的过滤关键词。

        Returns:
            若干段纯文本，按顺序发送即可完整展示。
        """
        try:
            infos = _REGISTRY.all()
        except Exception:  # noqa: BLE001
            infos = []
        if not infos:
            return ["[失败] 模板索引为空，请检查插件 data 目录是否完整。"]

        needle = (keyword or "").strip().split(" ")[0].lower()
        matched: List[TemplateInfo] = []
        for info in infos:
            if not needle:
                matched.append(info)
                continue
            haystack = [info.name, info.display] + list(info.aliases or [])
            if any(needle in str(item).lower() for item in haystack):
                matched.append(info)

        if not matched:
            return ["[提示] 没有匹配「%s」的模板。" % strip_emoji(str(keyword))]

        # 展示名即指令名：优先中文，且全局唯一，无需再加英文后缀消歧
        names = [_TEMPLATE_NAMES.get(item.name, item.name) for item in matched]

        # 先按固定宽度排成若干行，再按消息长度上限分片
        lines: List[str] = []
        current = ""
        for name in names:
            piece = name if not current else " " + name
            if current and len(current) + len(piece) > _LIST_LINE_WIDTH:
                lines.append(current)
                current = name
            else:
                current += piece
        if current:
            lines.append(current)

        header = "Petpet 模板清单（共 %d 个，已全部列出）：" % len(matched)
        messages: List[str] = []
        buffer = header
        for line in lines:
            if len(buffer) + len(line) + 1 > _LIST_MESSAGE_WIDTH:
                messages.append(buffer)
                buffer = line
            else:
                buffer = buffer + "\n" + line
        if buffer:
            messages.append(buffer)
        return messages


def _make_template_handler(template_name: str, display: str):
    """为一个模板创建符合 AstrBot 规范的指令处理函数。

    处理函数定义在本模块内，其 __module__ 即插件模块路径，
    AstrBot 加载插件时会自动把处理函数绑定到插件实例上。

    Args:
        template_name: 模板目录名，同时作为指令名。
        display: 展示用的主别名。

    Returns:
        可交给 filter.command 注册的异步生成器函数。
    """

    async def handler(self, event):
        async for result in self._run_command(self._handle_template, event, template_name):
            yield result

    safe_name = re.sub(r"\W", "_", template_name) or "template"
    handler.__name__ = "petpet_template_" + safe_name
    handler.__qualname__ = handler.__name__
    handler.__doc__ = "生成 Petpet 表情「%s」。" % display
    return handler


def _register_template_commands() -> int:
    """把全部模板注册为 AstrBot 标准指令。

    每个模板注册为一条独立指令：指令名优先取该模板的中文别名（英文指令名
    不再注册），别名为该模板其余未被占用的中文别名。这样 AstrBot 的指令
    管理可以识别、展示、启停每一条模板指令。

    Returns:
        成功注册的指令数量。
    """
    registered = 0
    for info, command_name, aliases in _COMMAND_PLAN:
        handler = _make_template_handler(info.name, command_name)
        try:
            filter.command(
                command_name=command_name,
                alias=aliases or None,
                desc="Petpet 表情模板「%s」" % command_name,
            )(handler)
            registered += 1
        except Exception as exc:  # noqa: BLE001 - 单个模板注册失败不影响其它模板
            logger.error("[petpet] 注册模板指令 %s 失败: %s", command_name, exc)
    return registered


_TEMPLATE_COMMAND_COUNT = _register_template_commands()
logger.info("[petpet] 已注册模板指令 %s 条", _TEMPLATE_COMMAND_COUNT)
