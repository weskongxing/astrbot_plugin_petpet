from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional

from PIL import Image

from .types import ElementV1, TemplateV1

__all__ = ["load_template_v1"]

_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")


def _read_numeric_frames(template_dir: str) -> List[Image.Image]:
    """读取模板目录中以纯数字命名的帧图片列表并转为 RGBA 格式。

    例如 0.png, 1.png, 2.png ... 按照数字大小升序排序。
    若不存在任何数字命名的帧图，返回空列表。

    Args:
        template_dir: 模板目录绝对或相对路径。

    Returns:
        按升序排列的 RGBA 图像列表。
    """
    if not os.path.isdir(template_dir):
        return []

    frame_files: List[tuple[int, str]] = []
    try:
        entries = os.listdir(template_dir)
    except OSError:
        return []

    for entry in entries:
        name, ext = os.path.splitext(entry)
        if ext.lower() in _IMAGE_EXTENSIONS and name.isdigit():
            frame_files.append((int(name), os.path.join(template_dir, entry)))

    frame_files.sort(key=lambda item: item[0])

    frames: List[Image.Image] = []
    for _, filepath in frame_files:
        try:
            with Image.open(filepath) as img:
                frames.append(img.convert("RGBA"))
        except Exception:
            continue

    return frames


def load_template_v1(template_dir: str, name: str = "") -> TemplateV1:
    """解析新格式模板目录下的 template.json，返回 TemplateV1 实例。

    Args:
        template_dir: 模板目录路径。
        name: 模板名称；若为空则默认取模板目录的文件夹名。

    Returns:
        解析构造的 TemplateV1 对象。

    Raises:
        FileNotFoundError: 当模板目录或 template.json 文件不存在时抛出。
        ValueError: 当 JSON 格式损坏无法解析时抛出。
    """
    if not os.path.exists(template_dir):
        raise FileNotFoundError(f"[失败] 模板目录不存在: {template_dir}")

    config_path = os.path.join(template_dir, "template.json")
    if not os.path.isfile(config_path):
        raise FileNotFoundError(f"[失败] 找不到 template.json: {config_path}")

    with open(config_path, "r", encoding="utf-8-sig") as f:
        data: Dict[str, Any] = json.load(f)

    dir_abs = os.path.abspath(template_dir)
    template_name = name if name else os.path.basename(dir_abs)

    raw_type = str(data.get("type", "image")).lower()
    tmpl_type = "gif" if raw_type == "gif" else "image"

    metadata = data.get("metadata", {})
    if not isinstance(metadata, dict):
        metadata = {}

    alias_field = metadata.get("alias", [])
    if isinstance(alias_field, list):
        aliases = [str(a) for a in alias_field]
    elif isinstance(alias_field, str):
        aliases = [alias_field]
    else:
        aliases = []

    raw_delay = data.get("delay")
    fps = data.get("fps")
    delay_int = 65
    raw_delay_list: Optional[List[int]] = None

    if isinstance(raw_delay, list) and len(raw_delay) > 0:
        raw_delay_list = [int(d) for d in raw_delay]
        delay_int = raw_delay_list[0]
    elif isinstance(raw_delay, (int, float)):
        delay_int = int(raw_delay)
    elif fps is not None and isinstance(fps, (int, float)) and fps > 0:
        delay_int = max(1, round(1000 / float(fps)))

    if delay_int <= 0:
        delay_int = 65

    canvas_info = data.get("canvas", {})
    if not isinstance(canvas_info, dict):
        canvas_info = {}

    canvas_width = canvas_info.get("width", 0)
    canvas_height = canvas_info.get("height", 0)
    canvas_color = str(canvas_info.get("color", "transparent"))

    raw_elements = data.get("elements", [])
    elements: List[ElementV1] = []
    if isinstance(raw_elements, list):
        for raw_e in raw_elements:
            if isinstance(raw_e, dict):
                elem_type = str(raw_e.get("type", "image")).lower()
                elements.append(ElementV1(type=elem_type, raw=raw_e))

    frames = _read_numeric_frames(dir_abs)

    tmpl = TemplateV1(
        name=template_name,
        path=dir_abs,
        type=tmpl_type,
        elements=elements,
        aliases=aliases,
        delay=delay_int,
        canvas_width=canvas_width,
        canvas_height=canvas_height,
        canvas_color=canvas_color,
        frame_count=len(frames),
        frames=frames,
    )

    # 附加私有扩展属性供渲染引擎获取完整配置
    setattr(tmpl, "_raw_canvas", canvas_info)
    if raw_delay_list is not None:
        setattr(tmpl, "_raw_delays", raw_delay_list)

    return tmpl
