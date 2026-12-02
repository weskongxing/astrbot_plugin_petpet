"""指令文本解析工具。

本模块不依赖 AstrBot，可在本地独立单元测试。负责把聊天文本解析为
「模板关键字 + 剩余参数」，并提取其中可能存在的 QQ 号。
"""

import re
from typing import Iterable, List, Optional, Sequence, Tuple

__all__ = [
    "DEFAULT_PREFIXES",
    "COMMAND_NAMES",
    "HELP_KEYWORDS",
    "LIST_KEYWORDS",
    "RANDOM_KEYWORDS",
    "strip_prefix",
    "split_first_token",
    "extract_qq",
    "build_alias_pattern",
    "build_keyword_pattern",
    "strip_at_text",
    "strip_emoji",
    "parse_command",
]

# 默认唤醒前缀字符集合，与 AstrBot 的 wake_prefix 习惯保持一致。
DEFAULT_PREFIXES = "/#!！"

# 由 @filter.command 专门处理的指令名，不进入别名正则。
COMMAND_NAMES = ("petpet", "pp")

# 保留关键字，不参与模板别名匹配。
HELP_KEYWORDS = ("help", "帮助", "?", "？")
LIST_KEYWORDS = ("list", "列表", "全部", "模板")
RANDOM_KEYWORDS = ("random", "随机")

_QQ_PATTERN = re.compile(r"(?<!\d)([0-9]{5,12})(?!\d)")
_CAPTION_SEPARATOR = re.compile(r"(?<!\S)--(?!\S)")

# 部分适配器会把 At 消息段渲染进纯文本，形如 @昵称(12345678)。
# 只清理带括号的确定形态，避免误删用户手写的 @12345678。
_AT_TEXT_PATTERN = re.compile(r"@[^\s@()]{0,64}\(\d{5,12}\)")


# 表情符号与符号装饰字符范围，用于净化模板别名等外部文本。
_EMOJI_PATTERN = re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E6-\U0001F1FF"
    "\u2B00-\u2BFF"
    "\uFE0F\u200D\u20E3"
    "]+"
)


def strip_emoji(text: str) -> str:
    """去掉文本中的表情符号与装饰字符。

    Petpet 原始模板数据里存在带表情符号的别名，插件对外输出前必须净化，
    以保证界面与消息中不出现表情符号。

    Args:
        text: 原始文本。

    Returns:
        净化后的文本。
    """
    if not text:
        return ""
    return _EMOJI_PATTERN.sub("", text).strip()


def strip_at_text(text: str) -> str:
    """去掉纯文本中被渲染出来的 At 占位片段。

    Args:
        text: 原始聊天文本。

    Returns:
        去掉 At 占位后的文本。
    """
    if not text:
        return ""
    return _AT_TEXT_PATTERN.sub(" ", text).strip()


def strip_prefix(text: str, prefixes: str = DEFAULT_PREFIXES) -> Tuple[str, bool]:
    """去掉文本开头的唤醒前缀。

    Args:
        text: 原始文本。
        prefixes: 前缀字符集合字符串。

    Returns:
        二元组 (去掉前缀后的文本, 是否原本带前缀)。
    """
    if not text:
        return "", False
    stripped = text.lstrip()
    if not stripped:
        return "", False
    if prefixes and stripped[0] in prefixes:
        return stripped[1:].strip(), True
    return stripped.rstrip(), False


def split_first_token(text: str) -> Tuple[str, str]:
    """按空白切出首个词元。

    Args:
        text: 输入文本。

    Returns:
        二元组 (首个词元, 剩余文本)。无词元时返回 ("", "")。
    """
    if not text:
        return "", ""
    stripped = text.strip()
    if not stripped:
        return "", ""
    parts = stripped.split(None, 1)
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], parts[1].strip()


def extract_qq(text: str) -> Optional[str]:
    """从文本中提取第一个长度 5 到 12 位的纯数字 QQ 号。

    Args:
        text: 输入文本。

    Returns:
        QQ 号字符串；未找到返回 None。
    """
    if not text:
        return None
    match = _QQ_PATTERN.search(text)
    if not match:
        return None
    return match.group(1)


def split_captions(text: str) -> Tuple[str, Tuple[str, ...]]:
    """Separate command arguments from literal, positional caption values."""
    command, *captions = _CAPTION_SEPARATOR.split(text)
    return command.strip(), tuple(caption.strip() for caption in captions)


def _usable_aliases(aliases: Iterable[str], command_names: Sequence[str]) -> List[str]:
    """过滤出可用于正则的别名。

    Args:
        aliases: 原始别名集合。
        command_names: 需要排除的指令名集合（小写比较）。

    Returns:
        去重且按长度降序排列的别名列表。
    """
    excluded = {name.lower() for name in command_names}
    result: List[str] = []
    seen = set()
    for alias in aliases:
        if not isinstance(alias, str):
            continue
        candidate = alias.strip()
        if not candidate or candidate.lower() in excluded:
            continue
        if any(ch.isspace() for ch in candidate):
            continue
        if candidate in seen:
            continue
        seen.add(candidate)
        result.append(candidate)
    result.sort(key=lambda item: (-len(item), item))
    return result


def build_alias_pattern(
    aliases: Iterable[str],
    prefixes: str = DEFAULT_PREFIXES,
    command_names: Sequence[str] = COMMAND_NAMES,
    require_prefix: bool = False,
) -> str:
    """构建用于 @filter.regex 的指令派发正则。

    正则会匹配「可选前缀 + 已知别名 + 边界」，其中边界为空白、结尾或常见标点。

    Args:
        aliases: 全部模板别名。
        prefixes: 唤醒前缀字符集合。
        command_names: 需要排除的指令名集合。
        require_prefix: 为 True 时正则强制要求唤醒前缀。

    Returns:
        正则表达式字符串；无可用别名时返回一个永不匹配的正则。
    """
    usable = _usable_aliases(aliases, command_names)
    if not usable:
        return r"(?!)"
    alternation = "|".join(re.escape(item) for item in usable)
    if require_prefix:
        head = r"^[%s]\s*" % re.escape(prefixes) if prefixes else r"^"
    else:
        head = r"^[%s]?\s*" % re.escape(prefixes) if prefixes else r"^"
    tail = r"(?=$|[\s@\[,，。;；!！?？:：、])"
    return head + "(?:" + alternation + ")" + tail


def build_keyword_pattern(
    command_names: Sequence[str] = COMMAND_NAMES,
    keywords: Iterable[str] = (),
    prefixes: str = DEFAULT_PREFIXES,
) -> str:
    """构建「指令名 + 关键字」无空格写法的派发正则。

    用于匹配 /petpet帮助、/petpet列表、/petpet随机 这类没有空格的写法。

    Args:
        command_names: 指令名集合，例如 petpet、pp。
        keywords: 关键字集合，例如 帮助、列表、随机。
        prefixes: 唤醒前缀字符集合。

    Returns:
        正则表达式字符串；无可用关键字时返回一个永不匹配的正则。
    """
    names = [str(name).strip() for name in command_names if str(name).strip()]
    words = [str(word).strip() for word in keywords if str(word).strip()]
    if not names or not words:
        return r"(?!)"
    name_alt = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    word_alt = "|".join(re.escape(word) for word in sorted(set(words), key=len, reverse=True))
    head = r"^[%s]?\s*" % re.escape(prefixes) if prefixes else r"^"
    tail = r"(?=$|[\s@\[,，。;；!！?？:：、])"
    return head + "(?:" + name_alt + r")(?:" + word_alt + r")" + tail


def parse_command(
    text: str,
    lookup,
    prefixes: str = DEFAULT_PREFIXES,
    command_names: Sequence[str] = COMMAND_NAMES,
    require_prefix: bool = False,
) -> Optional[Tuple[str, str, bool]]:
    """把一段聊天文本解析为模板关键字与剩余参数。

    解析规则：
    1. 去掉可选的唤醒前缀（若 require_prefix 为 True 则必须带前缀）；
    2. 若首个词元是 command_names 之一，则模板关键字取第二个词元；
    3. 否则首个词元即模板关键字，并交由 lookup 回调判定是否合法。

    Args:
        text: 原始聊天文本。
        lookup: 可调用对象，接收关键字字符串，返回真值表示命中。
        prefixes: 唤醒前缀字符集合。
        command_names: 指令名集合。
        require_prefix: 是否强制要求唤醒前缀。

    Returns:
        三元组 (模板关键字, 剩余参数, 是否带前缀)；无法解析时返回 None。
    """
    body, had_prefix = strip_prefix(text, prefixes)
    if require_prefix and not had_prefix:
        return None
    token, rest = split_first_token(body)
    if not token:
        return None

    lowered = token.lower()
    for name in sorted(command_names, key=len, reverse=True):
        name_lower = str(name).lower()
        if not name_lower:
            continue
        if lowered == name_lower:
            sub_token, sub_rest = split_first_token(rest)
            if not sub_token or not lookup(sub_token):
                return None
            return sub_token, sub_rest, had_prefix
        if lowered.startswith(name_lower) and len(token) > len(name):
            # 支持无空格写法，例如 /petpet帮助、/pp列表、/petpet随机
            suffix = token[len(name) :]
            if not lookup(suffix):
                return None
            return suffix, rest, had_prefix

    if not lookup(token):
        return None
    return token, rest, had_prefix
