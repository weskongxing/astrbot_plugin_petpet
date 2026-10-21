"""旧格式模板解析模块（data.json）。

解析 data.json 及其关联背景帧，构造 TemplateV4 实体对象。
严格遵守 docs/ref/ 下的 OldAvatarTemplate.kt 与 OldTextTemplate.kt 规则。
"""

import json
import os
import re
from typing import Any, List, Optional, Tuple

from .imageutil import load_frames
from .types import AvatarSlotV4, TemplateV4, TextSlotV4

__all__ = ["load_template_v4"]


def _eval_coord_val(val: Any, cw: int, ch: int) -> float:
    """计算单个坐标或尺寸值，支持数值与带 width/height/cw/ch 的算术表达式。

    Args:
        val: 输入数值或表达式字符串。
        cw: 画布宽度。
        ch: 画布高度。

    Returns:
        浮点数值。
    """
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)

    s = str(val).strip()
    s = s.replace("width", f"({cw})").replace("height", f"({ch})")
    s = s.replace("100cw", f"({cw})").replace("100ch", f"({ch})")
    s = re.sub(r"(\d+(?:\.\d+)?)cw", rf"(\1 * {cw} / 100.0)", s)
    s = re.sub(r"(\d+(?:\.\d+)?)ch", rf"(\1 * {ch} / 100.0)", s)

    # 仅允许数字和四则运算字符，防止代码执行隐患
    if re.match(r"^[0-9\.\+\-\*\/\(\)\s]+$", s):
        try:
            return float(eval(s, {"__builtins__": None}, {}))
        except Exception:
            pass
    try:
        return float(s)
    except Exception:
        return 0.0


def _parse_avatar_zoom_frames(raw_pos: Any, cw: int, ch: int) -> List[Optional[List[float]]]:
    """解析 ZOOM 类型的 avatar pos 逐帧坐标。

    Args:
        raw_pos: 原始 pos 字段。
        cw: 画布宽度。
        ch: 画布高度。

    Returns:
        逐帧 [x, y, w, h] 列表，帧为 None 时表示该帧不绘制。

    Raises:
        ValueError: 当 pos 结构无法识别为 4 元组时抛出。
    """
    if raw_pos is None:
        return []

    if not isinstance(raw_pos, list):
        raise ValueError("avatar ZOOM pos 必须为列表")

    # 单帧 [x, y, w, h]
    if len(raw_pos) == 4 and not isinstance(raw_pos[0], list):
        return [[_eval_coord_val(v, cw, ch) for v in raw_pos]]

    # 多帧列表 [[x, y, w, h], ...]
    frames: List[Optional[List[float]]] = []
    for item in raw_pos:
        if item is None:
            frames.append(None)
        elif isinstance(item, list) and len(item) == 4:
            frames.append([_eval_coord_val(v, cw, ch) for v in item])
        else:
            raise ValueError(f"无法识别的 ZOOM pos 帧结构: {item}")
    return frames


def _parse_avatar_deform_frames(raw_pos: Any, cw: int, ch: int) -> List[Optional[List[List[float]]]]:
    """解析 DEFORM 类型的 avatar pos 逐帧坐标（5 点 P4A）。

    Args:
        raw_pos: 原始 pos 字段。
        cw: 画布宽度。
        ch: 画布高度。

    Returns:
        逐帧 [[x, y] * 5] 列表，帧为 None 时表示该帧不绘制。

    Raises:
        ValueError: 当 pos 结构无法识别为 5 点结构时抛出。
    """
    if raw_pos is None:
        return []

    if not isinstance(raw_pos, list):
        raise ValueError("avatar DEFORM pos 必须为列表")

    # 单帧 5 点：[[x1,y1], [x2,y2], [x3,y3], [x4,y4], [x5,y5]]
    if len(raw_pos) == 5 and isinstance(raw_pos[0], list) and len(raw_pos[0]) == 2 and not isinstance(raw_pos[0][0], list):
        single_frame = [[_eval_coord_val(pt[0], cw, ch), _eval_coord_val(pt[1], cw, ch)] for pt in raw_pos]
        return [single_frame]

    # 多帧 5 点数组：[[ [x, y] * 5 ], ...]
    frames: List[Optional[List[List[float]]]] = []
    for item in raw_pos:
        if item is None:
            frames.append(None)
        elif isinstance(item, list) and len(item) == 5:
            pts: List[List[float]] = []
            for pt in item:
                if isinstance(pt, list) and len(pt) == 2:
                    pts.append([_eval_coord_val(pt[0], cw, ch), _eval_coord_val(pt[1], cw, ch)])
                else:
                    raise ValueError(f"DEFORM 点格式错误: {pt}")
            frames.append(pts)
        else:
            raise ValueError(f"无法识别的 DEFORM pos 帧结构: {item}")
    return frames


def _parse_text_frames(raw_pos: Any, cw: int, ch: int) -> List[Optional[List[Any]]]:
    """解析 text pos 逐帧坐标 [x, y, w]。

    Args:
        raw_pos: 原始 pos 字段。
        cw: 画布宽度。
        ch: 画布高度。

    Returns:
        逐帧 [x, y, w] 列表，其中 w 可以为 float 或 None。
    """
    if raw_pos is None:
        return [[0.0, 0.0, None]]

    if not isinstance(raw_pos, list):
        return [[0.0, 0.0, None]]

    # 单帧情况 [x, y] 或 [x, y, w]
    if len(raw_pos) in (2, 3) and not isinstance(raw_pos[0], list):
        x = _eval_coord_val(raw_pos[0], cw, ch)
        y = _eval_coord_val(raw_pos[1], cw, ch)
        w = _eval_coord_val(raw_pos[2], cw, ch) if len(raw_pos) == 3 else None
        return [[x, y, w]]

    # 多帧情况
    frames: List[Optional[List[Any]]] = []
    for item in raw_pos:
        if item is None:
            frames.append(None)
        elif isinstance(item, list) and len(item) >= 2:
            x = _eval_coord_val(item[0], cw, ch)
            y = _eval_coord_val(item[1], cw, ch)
            w = _eval_coord_val(item[2], cw, ch) if len(item) >= 3 else None
            frames.append([x, y, w])
        else:
            frames.append(None)
    return frames


def load_template_v4(template_dir: str, name: str = "") -> TemplateV4:
    """解析模板目录下的 data.json，返回 TemplateV4 实例。

    必须容错：缺失字段使用默认值；无法识别的 pos 抛出 ValueError 由调用方处理。
    同时读取模板目录内的数字命名背景帧图填充 frames / canvas_width / canvas_height / frame_count。

    Args:
        template_dir: 模板目录绝对路径或相对路径。
        name: 模板名称，未提供时取目录名。

    Returns:
        解析后的 TemplateV4 实例。

    Raises:
        FileNotFoundError: 当目录不存在或目录下缺少 data.json 时抛出。
        ValueError: 当关键 pos 结构非法无法识别时抛出。
    """
    if not os.path.isdir(template_dir):
        raise FileNotFoundError(f"[失败] 模板目录不存在: {template_dir}")

    json_path = os.path.join(template_dir, "data.json")
    if not os.path.isfile(json_path):
        raise FileNotFoundError(f"[失败] 模板元数据文件不存在: {json_path}")

    with open(json_path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)

    # 读取背景帧列表
    bg_frames = load_frames(template_dir)
    if bg_frames:
        frame_count = len(bg_frames)
        canvas_width = bg_frames[0].width
        canvas_height = bg_frames[0].height
    else:
        frame_count = 0
        canvas_width = 300
        canvas_height = 300

    tpl_name = name if name else os.path.basename(os.path.abspath(template_dir))
    tpl_type = str(data.get("type", "GIF")).upper()
    delay = int(data.get("delay", 65))
    reverse = bool(data.get("reverse", False))
    hidden = bool(data.get("hidden", False))
    in_random_list = bool(data.get("inRandomList", True))
    aliases = [str(a) for a in data.get("alias", [])]

    # 解析 avatar 列表
    avatars: List[AvatarSlotV4] = []
    for idx, a_raw in enumerate(data.get("avatar", [])):
        raw_type = str(a_raw.get("type", "TO")).upper()
        key = raw_type.lower()
        pos_type_raw = str(a_raw.get("posType", "ZOOM")).upper()
        pos_type = "DEFORM" if pos_type_raw == "DEFORM" else "ZOOM"

        # 解析 pos
        raw_pos = a_raw.get("pos")
        if pos_type == "DEFORM":
            pos_frames = _parse_avatar_deform_frames(raw_pos, canvas_width, canvas_height)
        else:
            pos_frames = _parse_avatar_zoom_frames(raw_pos, canvas_width, canvas_height)

        # 解析 crop 与 crop_type
        crop_type_raw = str(a_raw.get("cropType", "NONE")).upper()
        raw_crop = a_raw.get("crop")
        crop_val: Optional[Tuple[float, float, float, float]] = None
        crop_type = "NONE"

        if raw_crop and isinstance(raw_crop, list):
            if len(raw_crop) == 2:
                crop_val = (0.0, 0.0, float(raw_crop[0]), float(raw_crop[1]))
                crop_type = crop_type_raw if crop_type_raw in ("PIXEL", "PERCENT") else "PIXEL"
            elif len(raw_crop) == 4:
                crop_val = (float(raw_crop[0]), float(raw_crop[1]), float(raw_crop[2]), float(raw_crop[3]))
                crop_type = crop_type_raw if crop_type_raw in ("PIXEL", "PERCENT") else "PIXEL"

        round_flag = bool(a_raw.get("round", False))
        rotate_flag = bool(a_raw.get("rotate", False))
        angle_val = float(a_raw.get("angle", 0.0))
        origin_val = str(a_raw.get("origin", "DEFAULT")).upper()
        opacity_val = float(a_raw.get("opacity", 1.0))
        fit_val = str(a_raw.get("fit", "FILL")).upper()
        styles = [str(s).upper() for s in a_raw.get("style", [])]
        avatar_on_top = bool(a_raw.get("avatarOnTop", True))

        slot = AvatarSlotV4(
            index=idx,
            key=key,
            raw_type=raw_type,
            pos_type=pos_type,
            frames=pos_frames,
            round=round_flag,
            rotate=rotate_flag,
            angle=angle_val,
            origin=origin_val,
            opacity=opacity_val,
            fit=fit_val,
            style=styles,
            crop=crop_val,
            crop_type=crop_type,
            avatar_on_top=avatar_on_top,
        )
        avatars.append(slot)

    # 解析 text 列表
    texts: List[TextSlotV4] = []
    for idx, t_raw in enumerate(data.get("text", [])):
        raw_text = str(t_raw.get("text", ""))
        text_frames = _parse_text_frames(t_raw.get("pos"), canvas_width, canvas_height)
        color = str(t_raw.get("color", "#000000"))
        font = t_raw.get("font")
        size = int(t_raw.get("size", 30))
        align = str(t_raw.get("align", "LEFT")).upper()
        wrap_val = t_raw.get("wrap")
        wrap = str(wrap_val).upper() if wrap_val else None
        styles = [str(s).upper() for s in t_raw.get("style", [])]
        position_val = t_raw.get("position")
        position_str = str(position_val) if position_val else None
        greedy = bool(t_raw.get("greedy", False))
        stroke_color = t_raw.get("strokeColor")
        stroke_size = int(t_raw.get("strokeSize", 0))

        text_slot = TextSlotV4(
            index=idx,
            text=raw_text,
            frames=text_frames,
            color=color,
            font=str(font) if font else None,
            size=size,
            align=align,
            wrap=wrap,
            style=styles,
            position=position_str,
            greedy=greedy,
            stroke_color=str(stroke_color) if stroke_color else None,
            stroke_size=stroke_size,
        )
        texts.append(text_slot)

    return TemplateV4(
        name=tpl_name,
        path=os.path.abspath(template_dir),
        type=tpl_type,
        avatars=avatars,
        texts=texts,
        aliases=aliases,
        delay=delay,
        reverse=reverse,
        hidden=hidden,
        in_random_list=in_random_list,
        canvas_width=canvas_width,
        canvas_height=canvas_height,
        frame_count=frame_count,
        frames=bg_frames,
    )
