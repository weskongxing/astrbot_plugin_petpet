"""字体管理与加载模块。

提供字体名称匹配、本地 TTF 解析与 FreeTypeFont 缓存加载功能。
"""

import functools
import logging
import os
from typing import Any, List, Optional, Sequence, Tuple

from PIL import ImageFont

logger = logging.getLogger("petpet.fonts")

__all__ = ["FONT_DIR", "resolve_font", "load_font"]

# 动态计算字体目录，禁止硬编码盘符
FONT_DIR: str = os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "xmmt.dituon.petpet", "fonts")
)


def _strip_font_suffix(name_str: str) -> str:
    """去除字体名称中的常见后缀（如 -Bold、-Regular 等）并转为小写。

    Args:
        name_str: 原始字体名称或文件名。

    Returns:
        标准化后的基础名称字符串。
    """
    base = os.path.splitext(name_str)[0].strip().lower()
    for sfx in ("-bold", "-regular", "-medium", "_bold", "_regular", "_medium", "bold", "regular", "medium"):
        if base.endswith(sfx):
            base = base[:-len(sfx)]
            break
    return base.replace("-", "").replace("_", "").replace(" ", "")


def resolve_font(name: Optional[str], style: Sequence[str] = ()) -> Optional[str]:
    """把模板中的字体名解析为本地 ttf 绝对路径；解析不到返回 None。

    匹配规则：忽略大小写与 "-Bold"/"-Regular" 后缀做包含匹配。
    当 style 含 "BOLD" 且存在同族 Bold 字体时优先返回 Bold。

    Args:
        name: 字体名称，如 "MiSans"、"MiSans-Bold"、"Aller" 等。
        style: 样式列表或元组，如 ["BOLD"]。

    Returns:
        本地字体文件绝对路径，找不到时返回 None。
    """
    if name is None:
        return None
    if not isinstance(name, str):
        return None

    clean_name = name.strip()
    if not clean_name:
        return None

    if not os.path.isdir(FONT_DIR):
        logger.warning("[警告] 字体目录不存在: %s", FONT_DIR)
        return None

    try:
        available_files = [
            f for f in os.listdir(FONT_DIR)
            if f.lower().endswith((".ttf", ".otf", ".ttc"))
        ]
    except Exception as e:
        logger.warning("[警告] 读取字体目录失败: %s, 异常: %s", FONT_DIR, e)
        return None

    req_base = _strip_font_suffix(clean_name)
    is_bold_requested = any(str(s).upper() == "BOLD" for s in style)

    # 包含匹配候选集
    candidates: List[str] = []
    for f in available_files:
        f_base = _strip_font_suffix(f)
        f_lower = os.path.splitext(f)[0].lower()
        req_lower = clean_name.lower()

        # 匹配条件：base 相互包含 或 原始名称相互包含
        if (req_base and (req_base in f_base or f_base in req_base)) or (req_lower in f_lower or f_lower in req_lower):
            candidates.append(f)

    if not candidates:
        return None

    # 如果请求包含 BOLD 且存在含 bold 的文件，优先选择
    if is_bold_requested:
        bold_candidates = [f for f in candidates if "bold" in f.lower()]
        if bold_candidates:
            return os.path.join(FONT_DIR, bold_candidates[0])

    # 否则默认取第一个候选文件
    return os.path.join(FONT_DIR, candidates[0])


@functools.lru_cache(maxsize=128)
def _load_font_internal(size: int, font_path: Optional[str]) -> Any:
    """内部带缓存的字体加载函数。

    Args:
        size: 字体大小（至少为 1）。
        font_path: 本地字体绝对路径或 None。

    Returns:
        FreeTypeFont 实例或默认字体对象。
    """
    if font_path and os.path.isfile(font_path):
        try:
            return ImageFont.truetype(font_path, size=size)
        except Exception as e:
            logger.warning("[警告] 加载字体文件失败: %s, 异常: %s", font_path, e)

    return ImageFont.load_default()


def load_font(size: int, name: Optional[str] = None, style: Sequence[str] = ()) -> Any:
    """返回可直接用于 ImageDraw.text 的字体对象，找不到时回退 ImageFont.load_default()。

    必须带缓存（functools.lru_cache），size 至少为 1。

    Args:
        size: 字体字号大小。
        name: 字体名称，如 "MiSans"。
        style: 字体样式，如 ["BOLD"]。

    Returns:
        ImageFont.FreeTypeFont 或 ImageFont.ImageFont 对象。
    """
    safe_size = max(1, int(size))
    # 将 style 规范为 tuple 传入 resolve_font
    style_tuple: Tuple[str, ...] = tuple(str(s) for s in style) if style else ()
    font_path = resolve_font(name, style_tuple)
    return _load_font_internal(safe_size, font_path)
